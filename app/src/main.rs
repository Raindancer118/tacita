#![cfg_attr(windows, windows_subsystem = "windows")] // kein Konsolenfenster unter Windows

use tacita_app::app::TacitaApp;

fn main() -> eframe::Result {
    let options = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default()
            .with_title("Tacita")
            .with_inner_size([1440.0, 920.0])
            .with_min_inner_size([960.0, 640.0]),
        ..Default::default()
    };
    eframe::run_native("Tacita", options, Box::new(|cc| {
        Ok(Box::new(TacitaApp::new(&cc.egui_ctx)))
    }))
}
