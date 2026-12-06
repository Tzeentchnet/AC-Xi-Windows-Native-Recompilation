// ACXi port addition, 2026-12-05. SPDX-License-Identifier: MPL-2.0
//! Key, controller button and mouse button bindings for flight: the
//! `[bindings]` section of acxi-settings.ini.
//!
//! Each line names one action and every input that triggers it:
//! `gun = key:J, pad:a, mouse:left`. A listed action loses its default
//! inputs, and a listed input does only what it is listed for. Everything
//! else keeps the default layout. Menus, F4/F5 and View+Start are not
//! remappable, so a bad file cannot lock anyone out of the settings.
use sdl2::{controller::Button, keyboard::Keycode as K, mouse::MouseButton};
use std::collections::HashMap;

// Original clModeAction::eBTN values, merged by the native workButton hook.
pub const MISSILE: u32 = 1;
pub const GUN: u32 = 2;
pub const TARGET: u32 = 4;
pub const THROTTLE: u32 = 8;
pub const BRAKE: u32 = 16;
pub const VIEW: u32 = 256;
pub const LEVEL: u32 = 512;
pub const YAW_RIGHT: u32 = 4096;
pub const YAW_LEFT: u32 = 8192;
pub const PAUSE: u32 = 0x40000;
pub const RADAR: u32 = 0x80000;
/// The bits that go to the game. The ones above are host-side actions.
pub const GAME_BUTTONS: u32 = (1 << 24) - 1;
// Keyboard stand-ins for the left stick (flight) and right stick (free look).
// "Up" is the stick pushed away from you: W by default.
pub const STICK_UP: u32 = 1 << 24;
pub const STICK_DOWN: u32 = 1 << 25;
pub const STICK_LEFT: u32 = 1 << 26;
pub const STICK_RIGHT: u32 = 1 << 27;
pub const LOOK_UP: u32 = 1 << 28;
pub const LOOK_DOWN: u32 = 1 << 29;
pub const LOOK_LEFT: u32 = 1 << 30;
pub const LOOK_RIGHT: u32 = 1 << 31;

pub const ACTIONS: [(&str, u32); 19] = [
    ("gun", GUN), ("missile", MISSILE), ("target", TARGET), ("radar", RADAR),
    ("throttle", THROTTLE), ("brake", BRAKE), ("yaw_left", YAW_LEFT), ("yaw_right", YAW_RIGHT),
    ("view", VIEW), ("level", LEVEL), ("pause", PAUSE),
    ("stick_up", STICK_UP), ("stick_down", STICK_DOWN), ("stick_left", STICK_LEFT), ("stick_right", STICK_RIGHT),
    ("look_up", LOOK_UP), ("look_down", LOOK_DOWN), ("look_left", LOOK_LEFT), ("look_right", LOOK_RIGHT),
];

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum Trigger { Left, Right }
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum Source { Key(K), Pad(Button), Trigger(Trigger), Mouse(MouseButton) }

/// The built-in layout. `modern` is the F4 "Keyboard layout" choice.
pub fn default_actions(source: Source, modern: bool) -> u32 {
    match source {
        Source::Key(k) => match k {
            K::Q => YAW_LEFT, K::E => YAW_RIGHT, K::LCtrl | K::RCtrl => BRAKE,
            K::LShift | K::RShift => THROTTLE, K::Return => MISSILE, K::J => GUN,
            K::Space => if modern { THROTTLE } else { GUN },
            K::L => if modern { MISSILE } else { LEVEL }, K::G => LEVEL, K::T => TARGET,
            K::Tab => if modern { RADAR } else { TARGET }, K::M => RADAR, K::V => VIEW,
            K::Escape | K::F1 => PAUSE,
            K::W | K::Up => STICK_UP, K::S | K::Down => STICK_DOWN,
            K::A | K::Left => STICK_LEFT, K::D | K::Right => STICK_RIGHT,
            K::Kp8 => LOOK_UP, K::Kp2 => LOOK_DOWN, K::Kp4 => LOOK_LEFT, K::Kp6 => LOOK_RIGHT,
            _ => 0,
        },
        Source::Pad(b) => match b {
            Button::A => GUN, Button::B => MISSILE, Button::Y => TARGET,
            Button::LeftShoulder | Button::DPadLeft => YAW_LEFT,
            Button::RightShoulder | Button::DPadRight => YAW_RIGHT,
            Button::Start => PAUSE, Button::Back => RADAR, Button::RightStick => VIEW,
            Button::LeftStick => LEVEL, _ => 0,
        },
        Source::Trigger(Trigger::Right) => THROTTLE,
        Source::Trigger(Trigger::Left) => BRAKE,
        Source::Mouse(b) => match b {
            MouseButton::Left => GUN, MouseButton::Right => MISSILE, MouseButton::Middle => TARGET, _ => 0,
        },
    }
}

#[derive(Clone, Debug, Default, PartialEq)]
pub struct Bindings {
    /// Actions named in the file. Their default inputs no longer apply.
    replaced: u32,
    /// Inputs named in the file, with everything they are listed for.
    sources: HashMap<Source, u32>,
}

impl Bindings {
    pub fn actions(&self, source: Source, modern: bool) -> u32 {
        match self.sources.get(&source) {
            Some(&actions) => actions,
            None => default_actions(source, modern) & !self.replaced,
        }
    }
    pub fn is_custom(&self) -> bool { self.replaced != 0 }

    /// Reads the `[bindings]` section. Returns the bindings and a description
    /// of each line that was not used; such a line leaves its action at the
    /// defaults.
    pub fn from_settings(text: &str) -> (Self, Vec<String>) {
        let mut bindings = Self::default();
        let mut problems = Vec::new();
        let mut in_section = false;
        for (number, line) in text.lines().enumerate() {
            let line = line.trim();
            if line.starts_with('[') {
                in_section = line.eq_ignore_ascii_case("[bindings]");
                continue;
            }
            if !in_section || line.is_empty() || line.starts_with(';') || line.starts_with('#') {
                continue;
            }
            let problem = |text: String| format!("line {}: {text}", number + 1);
            let Some((name, value)) = line.split_once('=') else {
                problems.push(problem(format!("expected `action = inputs`, found `{line}`")));
                continue;
            };
            let name = name.trim();
            let Some(&(_, action)) = ACTIONS.iter().find(|(n, _)| n.eq_ignore_ascii_case(name)) else {
                problems.push(problem(format!("unknown action `{name}`")));
                continue;
            };
            let mut sources = Vec::new();
            let mut ok = true;
            for item in value.split(',').map(str::trim).filter(|s| !s.is_empty()) {
                if item.eq_ignore_ascii_case("none") { continue; }
                match parse_source(item) {
                    Ok(source) => sources.push(source),
                    Err(e) => { problems.push(problem(e)); ok = false; }
                }
            }
            if !ok { continue; }
            bindings.replaced |= action;
            for source in sources {
                *bindings.sources.entry(source).or_insert(0) |= action;
            }
        }
        (bindings, problems)
    }
}

fn parse_source(item: &str) -> Result<Source, String> {
    let Some((kind, name)) = item.split_once(':') else {
        return Err(format!("`{item}` needs a key:, pad: or mouse: prefix"));
    };
    let name = name.trim();
    match kind.trim().to_ascii_lowercase().as_str() {
        "key" => {
            let key = K::from_name(name).ok_or_else(|| format!("unknown key `{name}`"))?;
            if matches!(key, K::F4 | K::F5) {
                return Err(format!("`{item}` is reserved for the settings and overlay"));
            }
            Ok(Source::Key(key))
        }
        "pad" => {
            let lower = name.to_ascii_lowercase();
            Ok(match lower.as_str() {
                "lt" | "lefttrigger" => Source::Trigger(Trigger::Left),
                "rt" | "righttrigger" => Source::Trigger(Trigger::Right),
                "lb" => Source::Pad(Button::LeftShoulder),
                "rb" => Source::Pad(Button::RightShoulder),
                "l3" => Source::Pad(Button::LeftStick),
                "r3" => Source::Pad(Button::RightStick),
                "view" | "select" => Source::Pad(Button::Back),
                "menu" => Source::Pad(Button::Start),
                _ => Source::Pad(Button::from_string(&lower).ok_or_else(|| format!("unknown controller button `{name}`"))?),
            })
        }
        "mouse" => Ok(Source::Mouse(match name.to_ascii_lowercase().as_str() {
            "left" => MouseButton::Left, "right" => MouseButton::Right, "middle" => MouseButton::Middle,
            "x1" => MouseButton::X1, "x2" => MouseButton::X2,
            _ => return Err(format!("unknown mouse button `{name}`")),
        })),
        other => Err(format!("unknown input kind `{other}:`; use key:, pad: or mouse:")),
    }
}

/// Written below the settings when the file has no sections yet.
pub const TEMPLATE: &str = "\
[bindings]
; Remap flight controls here. Each line lists every input for one action:
;   action = input, input, ...
; A listed action loses its default inputs; a listed input does only what it
; is listed for. Leave the right side empty to unbind an action. Menus, F4, F5
; and View+Start always keep their defaults. F4 reloads this section.
; Inputs: key:<SDL key name> (J, Space, Left Ctrl, Keypad 8, ...)
;         pad:<a b x y lb rb lt rt l3 r3 view start dpup dpdown dpleft dpright
;              misc1 paddle1 paddle2 paddle3 paddle4 touchpad guide>
;         mouse:<left right middle x1 x2> (while the mouse is captured)
; Actions: gun missile target radar throttle brake yaw_left yaw_right view
;          level pause stick_up stick_down stick_left stick_right
;          look_up look_down look_left look_right
; Examples:
;   gun = key:J, pad:a, mouse:left
;   level = key:G, pad:x
";

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn defaults_apply_without_a_section_and_template_changes_nothing() {
        for text in ["", "resolution=2\n", TEMPLATE] {
            let (b, problems) = Bindings::from_settings(text);
            assert!(problems.is_empty() && !b.is_custom());
            assert_eq!(b.actions(Source::Key(K::J), true), GUN);
            assert_eq!(b.actions(Source::Key(K::Space), true), THROTTLE);
            assert_eq!(b.actions(Source::Key(K::Space), false), GUN);
            assert_eq!(b.actions(Source::Pad(Button::A), true), GUN);
            assert_eq!(b.actions(Source::Trigger(Trigger::Left), true), BRAKE);
            assert_eq!(b.actions(Source::Key(K::W), true), STICK_UP);
        }
    }

    #[test]
    fn a_listed_action_replaces_its_defaults_and_inputs_do_only_what_is_listed() {
        let text = "resolution=1\n[bindings]\nGun = key:Left Ctrl, pad:x, mouse:right\nbrake = key:B\n";
        let (b, problems) = Bindings::from_settings(text);
        assert!(problems.is_empty(), "{problems:?}");
        assert!(b.is_custom());
        // Gun moved: J, A and the left mouse button no longer fire.
        assert_eq!(b.actions(Source::Key(K::J), true), 0);
        assert_eq!(b.actions(Source::Pad(Button::A), true), 0);
        assert_eq!(b.actions(Source::Mouse(MouseButton::Left), true), 0);
        // Ctrl and the right mouse button now fire only the gun.
        assert_eq!(b.actions(Source::Key(K::LCtrl), true), GUN);
        assert_eq!(b.actions(Source::Mouse(MouseButton::Right), true), GUN);
        assert_eq!(b.actions(Source::Pad(Button::X), true), GUN);
        // Brake is only B now; the left trigger and right Ctrl lose it.
        assert_eq!(b.actions(Source::Key(K::B), true), BRAKE);
        assert_eq!(b.actions(Source::Trigger(Trigger::Left), true), 0);
        assert_eq!(b.actions(Source::Key(K::RCtrl), true), 0);
        // Untouched actions keep their defaults in both layouts.
        assert_eq!(b.actions(Source::Key(K::L), true), MISSILE);
        assert_eq!(b.actions(Source::Key(K::L), false), LEVEL);
        assert_eq!(b.actions(Source::Pad(Button::B), true), MISSILE);
    }

    #[test]
    fn one_input_can_do_several_actions_and_an_empty_line_unbinds() {
        let (b, problems) = Bindings::from_settings("[bindings]\ngun=pad:rt\nmissile = pad:RT\nview =\nradar = none\n");
        assert!(problems.is_empty(), "{problems:?}");
        assert_eq!(b.actions(Source::Trigger(Trigger::Right), true), GUN | MISSILE);
        assert_eq!(b.actions(Source::Key(K::V), true), 0);
        assert_eq!(b.actions(Source::Pad(Button::RightStick), true), 0);
        assert_eq!(b.actions(Source::Key(K::M), true), 0);
        assert_eq!(b.actions(Source::Key(K::Tab), true), 0);
    }

    #[test]
    fn bad_lines_are_reported_and_keep_their_defaults() {
        let text = "[bindings]\nguns = key:J\ngun = key:NoSuchKey, pad:a\nmissile = key:F4\n\
                    target = J\nview = mouse:wheel\nlevel = pad:nothing\nthrottle\nradar = joy:1\n[other]\ngun = key:K\n";
        let (b, problems) = Bindings::from_settings(text);
        assert_eq!(problems.len(), 8, "{problems:?}");
        assert!(problems[0].starts_with("line 2:"));
        assert!(!b.is_custom());
        assert_eq!(b.actions(Source::Key(K::J), true), GUN);
        assert_eq!(b.actions(Source::Key(K::K), true), 0);
        assert_eq!(b.actions(Source::Key(K::Return), true), MISSILE);
    }

    #[test]
    fn names_are_case_insensitive_and_aliases_match_sdl_names() {
        let (b, problems) = Bindings::from_settings("[BINDINGS]\nlevel = pad:LB, pad:leftshoulder, pad:View, KEY:space, Mouse:X1\n");
        assert!(problems.is_empty(), "{problems:?}");
        for source in [Source::Pad(Button::LeftShoulder), Source::Pad(Button::Back), Source::Key(K::Space), Source::Mouse(MouseButton::X1)] {
            assert_eq!(b.actions(source, true), LEVEL);
        }
    }

    #[test]
    fn game_and_host_actions_do_not_overlap() {
        let mut all = 0;
        for (_, bit) in ACTIONS {
            assert_eq!(bit.count_ones(), 1);
            assert_eq!(all & bit, 0);
            all |= bit;
        }
        assert_eq!(all & GAME_BUTTONS, GUN | MISSILE | TARGET | RADAR | THROTTLE | BRAKE | YAW_LEFT | YAW_RIGHT | VIEW | LEVEL | PAUSE);
    }
}
