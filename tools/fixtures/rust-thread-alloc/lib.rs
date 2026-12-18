#![no_std]

extern crate alloc;

use alloc::vec::Vec;
use core::hint::black_box;

#[inline(never)]
pub fn weighted_sum(input: u32) -> u32 {
    let count = (input % 4 + 2) as usize;
    let mut samples = Vec::with_capacity(count);
    for offset in 0..count {
        samples.push(input + offset as u32);
    }
    black_box(samples.as_slice()).iter().sum()
}
