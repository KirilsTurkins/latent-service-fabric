//! A CLR clock subscription retains its original activation wait through disposal.
use crate::{
    pump::{Pump, Readiness},
    timer,
};
use std::rc::Rc;

#[derive(Clone)]
pub struct Timer {
    deadline: u64,
    wait: Rc<timer::Timer>,
}

impl Timer {
    pub fn new(deadline: u64) -> Self {
        let wait = timer::Timer::new(move || {
            deadline.saturating_sub(crate::latent::clock::monotonic::now_nanos())
        });
        Self { deadline, wait }
    }

    pub fn deadline(&self) -> u64 {
        self.deadline
    }

    pub fn enter_poll() {
        Pump::reap_unpolled_before_ready();
    }

    pub fn ready(&self, now: u64) -> bool {
        if now < self.deadline {
            return false;
        }
        self.wait_only();
        true
    }

    pub fn wait_only(&self) {
        let interest: Rc<dyn Readiness> = self.wait.clone();
        Pump::current().poll(&[interest]);
    }
}
