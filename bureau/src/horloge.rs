//! Un réveil par minute, à la seconde zéro ; et tout de suite après une veille ou une remise à l'heure.

use rustix::time::{Itimerspec, TimerfdClockId, TimerfdFlags, TimerfdTimerFlags, Timespec, timerfd_create, timerfd_settime};
use std::os::fd::{AsFd, BorrowedFd, OwnedFd};

pub struct Minute(OwnedFd);

impl Minute {
    pub fn new() -> std::io::Result<Minute> {
        let m = Minute(timerfd_create(TimerfdClockId::Realtime, TimerfdFlags::CLOEXEC | TimerfdFlags::NONBLOCK)?);
        m.armer();
        Ok(m)
    }

    /// À rappeler à chaque réveil : l'heure murale compte la veille, et une horloge changée annule le minuteur, donc réveille.
    pub fn armer(&self) {
        let prochaine = (smoky_socle::temps::maintenant() / 60 + 1) * 60;
        let quand = Itimerspec { it_interval: Timespec { tv_sec: 0, tv_nsec: 0 }, it_value: Timespec { tv_sec: prochaine as i64, tv_nsec: 1_000_000 } };
        let _ = rustix::io::read(&self.0, &mut [0u8; 8]);
        let _ = timerfd_settime(&self.0, TimerfdTimerFlags::ABSTIME | TimerfdTimerFlags::CANCEL_ON_SET, &quand);
    }
}

impl AsFd for Minute {
    fn as_fd(&self) -> BorrowedFd<'_> {
        self.0.as_fd()
    }
}
