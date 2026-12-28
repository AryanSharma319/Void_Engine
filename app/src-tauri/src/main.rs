#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::{
    path::PathBuf,
    sync::Mutex,
};

use tauri::{Manager, RunEvent};
use tauri_plugin_shell::{
    process::{CommandChild, CommandEvent},
    ShellExt,
};

struct BackendProcess(Mutex<Option<CommandChild>>);

fn app_data_directory(app: &tauri::App) -> Result<PathBuf, Box<dyn std::error::Error>> {
    let directory = app.path().app_data_dir()?;
    std::fs::create_dir_all(directory.join("models"))?;
    std::fs::create_dir_all(directory.join("logs"))?;
    Ok(directory)
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .setup(|app| {
            // In development, run FastAPI separately using the documented uvicorn command.
            // Release builds automatically start the bundled backend sidecar.
            #[cfg(not(debug_assertions))]
            {
                let data_dir = app_data_directory(app)?;
                let resource_dir = app.path().resource_dir()?;
                let runtime_name = if cfg!(windows) {
                    "llama-server.exe"
                } else {
                    "llama-server"
                };
                let runtime_binary = resource_dir
                    .join("resources")
                    .join("runtime")
                    .join(runtime_name);

                if !runtime_binary.is_file() {
                    return Err(format!(
                        "Bundled llama.cpp runtime was not found at {}",
                        runtime_binary.display()
                    )
                    .into());
                }

                let database_path = data_dir.join("void.sqlite3");
                let model_directory = data_dir.join("models");
                let log_path = data_dir.join("logs").join("llama-server.log");

                let command = app
                    .shell()
                    .sidecar("void-backend")?
                    .env("VOID_API_HOST", "127.0.0.1")
                    .env("VOID_API_PORT", "8000")
                    .env("VOID_RUNTIME_HOST", "127.0.0.1")
                    .env("VOID_LLAMA_SERVER", runtime_binary.to_string_lossy().to_string())
                    .env("VOID_MODEL_PATH", model_directory.join("default.gguf").to_string_lossy().to_string())
                    .env("VOID_DATABASE_PATH", database_path.to_string_lossy().to_string())
                    .env("MODEL_DOWNLOAD_DIR", model_directory.to_string_lossy().to_string())
                    .env("VOID_RUNTIME_LOG", log_path.to_string_lossy().to_string())
                    .set_process_group(true)
                    .kill_on_drop(true);

                let (mut events, child) = command.spawn()?;
                app.manage(BackendProcess(Mutex::new(Some(child))));

                tauri::async_runtime::spawn(async move {
                    while let Some(event) = events.recv().await {
                        match event {
                            CommandEvent::Stdout(bytes) => {
                                println!("[void-backend] {}", String::from_utf8_lossy(&bytes));
                            }
                            CommandEvent::Stderr(bytes) => {
                                eprintln!("[void-backend] {}", String::from_utf8_lossy(&bytes));
                            }
                            CommandEvent::Error(error) => {
                                eprintln!("[void-backend] sidecar error: {error}");
                            }
                            CommandEvent::Terminated(status) => {
                                eprintln!("[void-backend] sidecar terminated: {status:?}");
                                break;
                            }
                            _ => {}
                        }
                    }
                });
            }

            Ok(())
        })
        .on_event(|app, event| {
            if let RunEvent::Exit = event {
                if let Some(state) = app.try_state::<BackendProcess>() {
                    if let Ok(mut child_slot) = state.0.lock() {
                        if let Some(mut child) = child_slot.take() {
                            let _ = child.kill();
                        }
                    }
                }
            }
        })
        .run(tauri::generate_context!())
        .expect("error while running Void Engine");
}
