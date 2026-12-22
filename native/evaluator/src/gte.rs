//! Single-vector GTE profile with SF=1 and signed projection intermediates.
pub type Matrix = [[i16; 3]; 3];
pub const IDENTITY: Matrix = [[4096, 0, 0], [0, 4096, 0], [0, 0, 4096]];

#[derive(Debug, Clone, Copy)]
pub struct Camera {
    pub rotation: Matrix,
    pub translation: [i32; 3],
    pub center: [i32; 2],
    pub focal: u16,
    pub depth_scale: i16,
    pub depth_bias: i32,
}

#[derive(Debug, PartialEq, Eq)]
pub struct Projected {
    pub xy: [i16; 2],
    pub depth: u16,
    pub cue: u16,
    pub flags: u32,
}

impl Projected {
    pub fn near_clipped(&self) -> bool {
        self.flags & (1 << 17) != 0
    }
}

fn quotient(h: u16, z: u16, flags: &mut u32) -> i64 {
    if u32::from(h) >= 2 * u32::from(z) {
        *flags |= 1 << 17;
        return 0x1ffff;
    }
    let shift = z.leading_zeros();
    let denominator = i64::from(z) << shift;
    let slot = (denominator - 0x7fc0) >> 7;
    let estimate = ((0x40000i64 / (256 + slot) + 1) >> 1).max(257);
    let residual = (0x2000080 - denominator * estimate) >> 8;
    let reciprocal = (residual * estimate + 128) >> 8;
    ((((i64::from(h) << shift) * reciprocal) + 32768) >> 16).min(0x1ffff)
}

fn sat(value: i64, min: i64, max: i64, flags: &mut u32, bit: usize) -> i64 {
    if !(min..=max).contains(&value) {
        *flags |= 1 << bit;
    }
    value.clamp(min, max)
}

fn mac0(value: i64, flags: &mut u32) -> i64 {
    if value > i64::from(i32::MAX) {
        *flags |= 1 << 16
    }
    if value < i64::from(i32::MIN) {
        *flags |= 1 << 15
    }
    value
}

fn accumulate(row: [i16; 3], v: [i16; 3], bias: i32, axis: usize, flags: &mut u32) -> i64 {
    let mut sum = i64::from(bias) << 12;
    for (a, b) in row.into_iter().zip(v) {
        sum += i64::from(a) * i64::from(b);
        if sum >= (1 << 43) {
            *flags |= 1 << (30 - axis)
        }
        if sum < -(1 << 43) {
            *flags |= 1 << (27 - axis)
        }
        sum = (sum << 20) >> 20;
    }
    sum >> 12
}

impl Camera {
    pub fn project(&self, v: [i16; 3]) -> Projected {
        let mut flags = 0;
        let mac =
            [0, 1, 2].map(|i| accumulate(self.rotation[i], v, self.translation[i], i, &mut flags));
        let ir = [0, 1, 2].map(|i| sat(mac[i], -32768, 32767, &mut flags, 24 - i));
        let depth = sat(mac[2], 0, 65535, &mut flags, 18) as u16;
        let scale = quotient(self.focal, depth, &mut flags);
        let xy = [0, 1].map(|i| {
            let value = mac0(i64::from(self.center[i]) + ir[i] * scale, &mut flags);
            sat(value >> 16, -1024, 1023, &mut flags, 14 - i) as i16
        });
        let fog = mac0(
            i64::from(self.depth_bias) + i64::from(self.depth_scale) * scale,
            &mut flags,
        );
        let cue = sat(fog >> 12, 0, 4096, &mut flags, 12) as u16;
        if flags & 0x7f87e000 != 0 {
            flags |= 1 << 31
        }
        Projected {
            xy,
            depth,
            cue,
            flags,
        }
    }
}

pub fn signed_area([a, b, c]: [[i16; 2]; 3]) -> i64 {
    let [x, y] = a.map(i64::from);
    (i64::from(b[0]) - x) * (i64::from(c[1]) - y) - (i64::from(c[0]) - x) * (i64::from(b[1]) - y)
}

pub fn visible(triangle: [&Projected; 3], double_sided: bool) -> bool {
    let area = signed_area(triangle.map(|p| p.xy));
    triangle.iter().all(|p| !p.near_clipped()) && (area > 0 || (double_sided && area < 0))
}

#[derive(Clone, Copy)]
pub struct Lighting {
    pub direction: Matrix,
    pub color: Matrix,
    pub ambient: [i32; 3],
    pub far: [i32; 3],
}

impl Lighting {
    pub fn shade(&self, normal: Option<[i16; 3]>, base: [u8; 3], cue: Option<u16>) -> [u8; 3] {
        let transform = |matrix: Matrix, v, bias: [i32; 3]| {
            [0, 1, 2].map(|i| accumulate(matrix[i], v, bias[i], i, &mut 0).clamp(0, 32767) as i16)
        };
        let strength = normal
            .map(|v| {
                transform(
                    self.color,
                    transform(self.direction, v, [0; 3]),
                    self.ambient,
                )
            })
            .unwrap_or([4096; 3]);
        [0, 1, 2].map(|i| {
            let initial = i64::from(base[i]) * i64::from(strength[i]) * 16;
            let delta = (i64::from(self.far[i]) - (initial >> 12)).clamp(-32768, 32767);
            ((initial + delta * i64::from(cue.unwrap_or(0).min(4096))) >> 16).clamp(0, 255) as u8
        })
    }
}
