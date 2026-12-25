//! Bus D-Bus privé pour les essais : aucun service de la machine n'y répond.

use std::io::{BufRead, BufReader};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicU32, Ordering::Relaxed};
use std::time::Duration;
use tokio::sync::mpsc::UnboundedReceiver;

/// La CI peut se figer longtemps : ce délai ne sert qu'à finir un essai vraiment bloqué.
pub const LONG: Duration = Duration::from_secs(300);

pub struct Bus {
    daemon: Child,
    pub adresse: String,
}

impl Drop for Bus {
    fn drop(&mut self) {
        let _ = self.daemon.kill();
        let _ = self.daemon.wait();
    }
}

impl Bus {
    pub fn new() -> Bus {
        static N: AtomicU32 = AtomicU32::new(0);
        let conf = std::env::temp_dir().join(format!("smoky-bus-{}-{}.conf", std::process::id(), N.fetch_add(1, Relaxed)));
        std::fs::write(&conf, "<!DOCTYPE busconfig PUBLIC \"-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN\" \"http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd\">
            <busconfig><type>session</type><listen>unix:tmpdir=/tmp</listen><auth>EXTERNAL</auth>
            <policy context=\"default\"><allow send_destination=\"*\" eavesdrop=\"true\"/><allow eavesdrop=\"true\"/><allow own=\"*\"/></policy></busconfig>").unwrap();
        let mut daemon = Command::new("dbus-daemon").arg(format!("--config-file={}", conf.display())).args(["--nofork", "--print-address=1"])
            .stdout(Stdio::piped()).spawn().expect("dbus-daemon est nécessaire à ces essais (paquet dbus-daemon)");
        let mut adresse = String::new();
        BufReader::new(daemon.stdout.take().unwrap()).read_line(&mut adresse).unwrap();
        let _ = std::fs::remove_file(conf);
        Bus { daemon, adresse: adresse.trim().into() }
    }
    pub async fn relier(&self) -> zbus::Connection {
        zbus::connection::Builder::address(self.adresse.as_str()).build().await.unwrap()
    }
}

/// Le premier message qui convient ; les autres (états intermédiaires) sont passés.
pub async fn attendre<T: std::fmt::Debug, R>(r: &mut UnboundedReceiver<T>, mut voulu: impl FnMut(&T) -> Option<R>) -> R {
    let cherche = async {
        loop {
            let m = r.recv().await.expect("le service s'est arrêté");
            if let Some(x) = voulu(&m) {
                return x;
            }
        }
    };
    tokio::time::timeout(LONG, cherche).await.expect("rien reçu")
}

pub fn dans_un_fil<F: Future<Output = ()>>(f: F) {
    tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap().block_on(f);
}
