use std::collections::HashMap;
use std::path::PathBuf;

fn main() {
    let ici = PathBuf::from(std::env::var_os("CARGO_MANIFEST_DIR").unwrap());
    // `import { … } from "@smoky"` : thème et composants du socle commun aux applis en Rust
    let bibliotheque = HashMap::from([("smoky".to_string(), ici.join("../musique/socle/ui/smoky.slint"))]);
    let reglages =
        slint_build::CompilerConfiguration::new().with_library_paths(bibliotheque).with_style("fluent-dark".into());
    slint_build::compile_with_config("ui/app.slint", reglages).unwrap();
}
