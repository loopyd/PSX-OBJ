//! Observations from scripts/gte_fixture.py on Redux revision 4379077702fd.
use psx_evaluator::gte::{Camera, IDENTITY, Lighting, visible};

const CAMERA: Camera = Camera {
    rotation: IDENTITY,
    translation: [0; 3],
    center: [0; 2],
    focal: 256,
    depth_scale: 0,
    depth_bias: 0,
};

#[test]
fn projection_boundaries() {
    for (pan, x) in [(0, 0), (32767, 0), (32768, 1), (65535, 1)] {
        let camera = Camera {
            center: [pan, 0],
            ..CAMERA
        };
        let p = camera.project([1, -1, 512]);
        assert_eq!((p.xy, p.depth, p.flags), ([x, -1], 512, 0));
    }
    for (z, xy, flags) in [
        (127, [5, -8], 0x80020000),
        (128, [5, -8], 0x80020000),
        (129, [5, -8], 0),
        (301, [2, -4], 0),
        (-1, [5, -8], 0x80060000),
    ] {
        let p = CAMERA.project([3, -4, z]);
        assert_eq!((p.xy, p.depth, p.flags), (xy, z.max(0) as u16, flags));
        assert_eq!(p.near_clipped(), z <= 128);
    }
    let p = CAMERA.project([32767, -32768, 256]);
    assert_eq!((p.xy, p.flags), ([1023, -1024], 0x80006000));
}

#[test]
fn winding() {
    let [a, b, c] = [[0, 0, 256], [4, 0, 256], [0, 4, 256]].map(|v| CAMERA.project(v));
    assert!(visible([&a, &b, &c], false));
    assert!(!visible([&a, &c, &b], false));
    assert!(visible([&a, &c, &b], true));
    assert!(!visible([&a, &a, &c], true));
}

#[test]
fn directional_light_and_depth() {
    for (z, cue, lit, unlit) in [
        (4096, 0, [16, 24, 160], [64, 96, 128]),
        (4096, 2048, [16, 28, 104], [40, 64, 88]),
        (-4096, 0, [16, 24, 32], [64, 96, 128]),
        (-4096, 2048, [16, 28, 40], [40, 64, 88]),
    ] {
        let mut direction = IDENTITY;
        direction[2][2] = z;
        let light = Lighting {
            direction,
            color: IDENTITY,
            ambient: [1024; 3],
            far: [256, 512, 768],
        };
        assert_eq!(
            light.shade(Some([0, 0, 4096]), [64, 96, 128], Some(cue)),
            lit
        );
        assert_eq!(light.shade(None, [64, 96, 128], Some(cue)), unlit);
    }
}
