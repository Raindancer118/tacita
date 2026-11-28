#![cfg_attr(windows, windows_subsystem = "windows")] // kein Konsolenfenster unter Windows

use tarnkappe_app::app::TarnkappeApp;

fn main() -> eframe::Result {
    let options = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default()
            .with_title("Tarnkappe")
            .with_inner_size([1280.0, 820.0])
            .with_min_inner_size([960.0, 640.0]),
        ..Default::default()
    };
    eframe::run_native("Tarnkappe", options, Box::new(|cc| {
        Ok(Box::new(TarnkappeApp::new(&cc.egui_ctx)))
    }))
}
