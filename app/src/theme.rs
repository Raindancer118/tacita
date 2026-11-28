//! Hausstil: neutrale Flächen ohne Farbstich, Haarlinien statt Schatten, Tinte als Aktion,
//! Grün nur für das, was gerade läuft.

use egui::{Color32, FontData, FontDefinitions, FontFamily, FontId, Stroke, Theme};

#[derive(Clone, Copy)]
pub struct Palette {
    pub bg: Color32,
    pub surface: Color32,
    pub surface2: Color32,
    pub line: Color32,
    pub line_strong: Color32,
    pub field_border: Color32,
    pub text1: Color32,
    pub text2: Color32,
    pub text3: Color32,
    pub ink: Color32,
    pub on_ink: Color32,
    pub live: Color32,
    pub ok: Color32,
    pub warn: Color32,
    pub err: Color32,
    /// Die Schwärzung selbst: immer echtes Schwarz, auch im Dunkelmodus
    pub redact: Color32,
}

fn hex(v: u32) -> Color32 {
    Color32::from_rgb((v >> 16) as u8, (v >> 8) as u8, v as u8)
}

pub fn palette(dark: bool) -> Palette {
    if dark {
        Palette {
            bg: hex(0x161616), surface: hex(0x202020), surface2: hex(0x2a2a2a), line: hex(0x393939),
            line_strong: hex(0x545454), field_border: hex(0x6e6e6e), text1: hex(0xf2f2f2), text2: hex(0xb7b7b7),
            text3: hex(0x898989), ink: hex(0xc3c7ce), on_ink: hex(0x101214), live: hex(0x4cb86a),
            ok: hex(0x4bcb71), warn: hex(0xf8ae00), err: hex(0xfd7468), redact: Color32::BLACK,
        }
    } else {
        Palette {
            bg: hex(0xfafafa), surface: hex(0xffffff), surface2: hex(0xf0f0f0), line: hex(0xe1e1e1),
            line_strong: hex(0xc5c5c5), field_border: hex(0x8c8c8c), text1: hex(0x161616), text2: hex(0x4d4d4d),
            text3: hex(0x6c6c6c), ink: hex(0x181b1f), on_ink: Color32::WHITE, live: hex(0x2e9e52),
            ok: hex(0x007834), warn: hex(0xb07a00), err: hex(0xb6322d), redact: Color32::BLACK,
        }
    }
}

pub const SEMIBOLD: &str = "semibold";

pub fn sans(size: f32) -> FontId {
    FontId::new(size, FontFamily::Proportional)
}

pub fn strong(size: f32) -> FontId {
    FontId::new(size, FontFamily::Name(SEMIBOLD.into()))
}

pub fn mono(size: f32) -> FontId {
    FontId::new(size, FontFamily::Monospace)
}

pub fn install_fonts(ctx: &egui::Context) {
    let mut fonts = FontDefinitions::default();
    let add = |fonts: &mut FontDefinitions, name: &str, bytes: &'static [u8]| {
        fonts.font_data.insert(name.into(), std::sync::Arc::new(FontData::from_static(bytes)));
    };
    add(&mut fonts, "jakarta", include_bytes!("../assets/fonts/PlusJakartaSans-Regular.ttf"));
    add(&mut fonts, "jakarta-semibold", include_bytes!("../assets/fonts/PlusJakartaSans-SemiBold.ttf"));
    add(&mut fonts, "jetbrains", include_bytes!("../assets/fonts/JetBrainsMono-Regular.ttf"));
    let fallback: Vec<String> = fonts.families[&FontFamily::Proportional].clone();
    let mut prop = vec!["jakarta".to_string()];
    prop.extend(fallback.iter().cloned());
    let mut semi = vec!["jakarta-semibold".to_string()];
    semi.extend(fallback.iter().cloned());
    fonts.families.insert(FontFamily::Proportional, prop);
    fonts.families.insert(FontFamily::Name(SEMIBOLD.into()), semi);
    fonts.families.get_mut(&FontFamily::Monospace).unwrap().insert(0, "jetbrains".into());
    ctx.set_fonts(fonts);
}

/// egui-Widgets (Eingabefeld, Auswahl, Scrollbalken) an die Palette anpassen.
pub fn apply(ctx: &egui::Context, dark: bool) {
    let p = palette(dark);
    let theme = if dark { Theme::Dark } else { Theme::Light };
    let mut v = if dark { egui::Visuals::dark() } else { egui::Visuals::light() };
    v.panel_fill = p.bg;
    v.window_fill = p.surface;
    v.extreme_bg_color = p.surface;
    v.faint_bg_color = p.surface2;
    v.override_text_color = Some(p.text1);
    v.window_stroke = Stroke::new(1.0, p.line);
    v.window_shadow = egui::Shadow::NONE;
    v.popup_shadow = egui::Shadow { offset: [0, 4], blur: 12, spread: 0, color: Color32::from_black_alpha(40) };
    v.selection.bg_fill = p.surface2;
    v.selection.stroke = Stroke::new(1.0, p.text1);
    for w in [&mut v.widgets.inactive, &mut v.widgets.hovered, &mut v.widgets.active, &mut v.widgets.open,
              &mut v.widgets.noninteractive] {
        w.corner_radius = 4.into();
        w.expansion = 0.0;
        w.fg_stroke = Stroke::new(1.0, p.text1);
    }
    v.widgets.noninteractive.bg_stroke = Stroke::new(1.0, p.line);
    v.widgets.inactive.bg_fill = p.surface;
    v.widgets.inactive.weak_bg_fill = p.surface;
    v.widgets.inactive.bg_stroke = Stroke::new(1.0, p.field_border);
    v.widgets.hovered.bg_fill = p.surface2;
    v.widgets.hovered.weak_bg_fill = p.surface2;
    v.widgets.hovered.bg_stroke = Stroke::new(1.0, p.text2);
    v.widgets.active.bg_fill = p.surface2;
    v.widgets.active.weak_bg_fill = p.surface2;
    v.widgets.active.bg_stroke = Stroke::new(2.0, p.ink);
    v.widgets.open = v.widgets.active;
    ctx.set_visuals_of(theme, v);
    ctx.style_mut_of(theme, |s| {
        s.spacing.item_spacing = egui::vec2(8.0, 8.0);
        s.spacing.button_padding = egui::vec2(14.0, 8.0);
        s.spacing.interact_size.y = 36.0;
        s.text_styles.insert(egui::TextStyle::Body, sans(15.0));
        s.text_styles.insert(egui::TextStyle::Button, strong(14.0));
        s.text_styles.insert(egui::TextStyle::Small, sans(13.0));
        s.text_styles.insert(egui::TextStyle::Monospace, mono(13.0));
        s.text_styles.insert(egui::TextStyle::Heading, strong(24.0));
    });
    ctx.set_theme(theme);
}
