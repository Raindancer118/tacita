#![cfg_attr(windows, windows_subsystem = "windows")] // kein Konsolenfenster unter Windows

use tacita_app::app::TacitaApp;
use tacita_app::start;

fn main() {
    start::install_panic_hook();
    let glow = start::wants_glow();
    start::log(&format!("Start {} mit {}", env!("CARGO_PKG_VERSION"), if glow { "OpenGL" } else { "wgpu" }));
    let options = eframe::NativeOptions {
        renderer: if glow { eframe::Renderer::Glow } else { eframe::Renderer::Wgpu },
        viewport: egui::ViewportBuilder::default()
            .with_title("Tacita")
            .with_inner_size([1440.0, 920.0])
            .with_min_inner_size([960.0, 640.0])
            .with_icon(eframe::icon_data::from_png_bytes(include_bytes!("../assets/tacita.png")).unwrap_or_default()),
        ..Default::default()
    };
    let result = eframe::run_native("Tacita", options, Box::new(|cc| {
        start::log("Fenster geöffnet");
        Ok(Box::new(TacitaApp::new(&cc.egui_ctx)))
    }));
    if let Err(e) = result {
        let msg = format!("Grafikausgabe: {e}");
        if !start::retry_with_glow(&msg) {
            start::show_error(&format!("Tacita konnte kein Fenster öffnen. {msg}"));
        }
        std::process::exit(1);
    }
    start::log("Beendet");
}
