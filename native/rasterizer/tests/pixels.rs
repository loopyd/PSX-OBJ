use psx_rasterizer::*;

fn rect(rgb: u8) -> [Vertex; 4] {
    [[0, 0], [8, 0], [0, 4], [8, 4]].map(|xy| Vertex {
        xy,
        rgb: [rgb; 3],
        uv: [xy[0] as u8 * 8, 0],
    })
}
fn texture(depth: Depth) -> Texture {
    Texture {
        page: [64, 0],
        clut: [0, 32],
        depth,
        window_mask: [0; 2],
        window_offset: [0; 2],
        raw: true,
    }
}

#[test]
fn shared_edge_clipped() {
    let mut v = Vram::default();
    v.quad(
        Draw {
            offset: [1, 2],
            clip: [2, 1, 7, 5],
            blend: Some(Blend::Add),
            ..Draw::default()
        },
        rect(64),
    );
    for y in 0..8 {
        for x in 0..10 {
            assert_eq!(
                v.read([x, y]),
                if (2..=7).contains(&x) && (2..6).contains(&y) {
                    8 * 1057
                } else {
                    0
                }
            );
        }
    }
}

#[test]
fn affine_midpoint_and_transparency() {
    let mut v = Vram::default();
    v.upload([0, 0], [8, 1], &[31; 8], Mask::default()).unwrap();
    v.upload([72, 0], [1, 1], &[0x8000], Mask::default())
        .unwrap();
    v.upload([96, 0], [1, 1], &[0x1234], Mask::default())
        .unwrap();
    let state = Draw {
        texture: Some(texture(Depth::Direct)),
        dither: true,
        ..Draw::default()
    };
    v.quad(state, rect(0));
    assert_eq!(&v.words()[..5], &[31, 0x8000, 31, 31, 0x1234]);
    let mut t = texture(Depth::Direct);
    t.raw = false;
    v.quad(
        Draw {
            texture: Some(t),
            dither: false,
            ..state
        },
        rect(128),
    );
    assert_eq!(v.read([4, 0]), 0x1234);
    v.quad(
        Draw {
            texture: Some(t),
            dither: false,
            ..state
        },
        rect(64),
    );
    assert_eq!(v.read([4, 0]) & 31, 10);
    let mut gradient = rect(0);
    gradient[1].rgb = [128; 3];
    gradient[3].rgb = [128; 3];
    v.quad(
        Draw {
            gouraud: true,
            ..Draw::default()
        },
        gradient,
    );
    assert_eq!(v.read([4, 0]), 8 * 1057);
}

#[test]
fn window_clut_and_index_order() {
    let mut v = Vram::default();
    v.upload([64, 0], [1, 1], &[0x4321], Mask::default())
        .unwrap();
    for (x, c) in [(3, 5), (0x43, 6)] {
        v.upload([x, 32], [1, 1], &[c], Mask::default()).unwrap();
    }
    let mut t = texture(Depth::Indexed4);
    t.window_mask = [1, 0];
    assert_eq!(v.sample(t, [10, 0]), 5);
    assert_eq!(v.sample(texture(Depth::Indexed8), [1, 0]), 6);
}

#[test]
fn dither_follows_framebuffer() {
    let mut v = Vram::default();
    let state = Draw {
        offset: [1, 0],
        gouraud: true,
        dither: true,
        ..Draw::default()
    };
    v.quad(state, rect(64));
    for x in 1..=8 {
        assert_eq!(v.read([x, 0]), (8 - (x % 2 == 0) as u16) * 1057)
    }
    v.quad(
        Draw {
            dither: false,
            ..state
        },
        rect(64),
    );
    assert_eq!(
        &v.words()[..10],
        &[0, 8456, 8456, 8456, 8456, 8456, 8456, 8456, 8456, 0]
    );
}

#[test]
fn seek_replays_masked_feedback() {
    let mut v = Vram::default();
    v.upload(
        [0, 0],
        [1, 1],
        &[13],
        Mask {
            test: false,
            force: true,
        },
    )
    .unwrap();
    let checkpoint = v.clone();
    let replay = |v: &mut Vram| {
        v.quad(
            Draw {
                mask: Mask {
                    test: true,
                    force: false,
                },
                ..Draw::default()
            },
            rect(0),
        );
        v.copy([0, 0], [64, 0], [1, 1], Mask::default()).unwrap();
        v.quad(
            Draw {
                texture: Some(texture(Depth::Direct)),
                offset: [0, 8],
                ..Draw::default()
            },
            rect(0),
        );
        assert_eq!(v.read([0, 8]), 0x800d);
    };
    replay(&mut v);
    let mut restored = checkpoint.clone();
    replay(&mut restored);
    assert_eq!(v.words(), restored.words());
    assert!(v.upload([0, 0], [2, 1], &[1], Mask::default()).is_err());
    assert!(v == restored);
}

#[test]
fn packet_order_and_checkpoint() {
    let initial = Vram::default();
    let draw = |c| Command::Quad(Draw::default(), rect(c));
    for [first, last] in [[64, 128], [128, 64]] {
        let list = Sequence::table(vec![
            vec![],
            vec![draw(first), draw(last)],
            vec![Command::Copy {
                from: [0; 2],
                to: [16, 0],
                size: [1; 2],
                mask: Mask::default(),
            }],
        ]);
        assert_eq!(list.origin(), Order::OrderingTable);
        let mut replay = list.start(&initial);
        assert!(replay.step().unwrap());
        assert_eq!(replay.position(), 1);
        assert_eq!(replay.surface().read([0, 0]), u16::from(first >> 3) * 1057);
        let saved = replay.clone();
        let result = replay.finish().unwrap();
        assert_eq!(result.read([16, 0]), u16::from(last >> 3) * 1057);
        assert!(saved.finish().unwrap() == result);
    }
    let estimate = Sequence::synthesized(vec![(1, draw(64)), (2, draw(128))]);
    assert_eq!(estimate.origin(), Order::Synthesized);
    assert_eq!(
        estimate.start(&initial).finish().unwrap().read([0, 0]),
        8 * 1057
    );
    let recorded = Sequence::recorded(vec![draw(64), draw(128)]);
    assert_eq!(recorded.origin(), Order::Recorded);
    assert_eq!(
        recorded.start(&initial).finish().unwrap().read([0, 0]),
        16 * 1057
    );
}

#[test]
fn trace_one_bit_mismatch() {
    let mut initial = Vram::default();
    initial
        .upload([64, 0], [1, 1], &[3], Mask::default())
        .unwrap();
    initial
        .upload([3, 32], [1, 1], &[0x8001], Mask::default())
        .unwrap();
    let state = Draw {
        texture: Some(texture(Depth::Indexed4)),
        ..Draw::default()
    };
    let masked = Draw {
        mask: Mask {
            test: true,
            force: false,
        },
        ..Draw::default()
    };
    let sequence = Sequence::recorded(vec![
        Command::Quad(state, rect(0)),
        Command::Quad(masked, rect(64)),
    ]);
    let replay = sequence.start(&initial);
    let observed = replay.clone().finish().unwrap().read([0, 0]);
    let expected = 0x8000;
    assert_eq!(expected ^ observed, 1);
    let trace = replay.trace([0, 0]).unwrap();
    assert_eq!(trace.len(), 2);
    let (index, first) = &trace[0];
    assert_eq!((*index, first.before, first.after), (0, 0, observed));
    let sample = first.sample.unwrap();
    assert_eq!(sample.address, [64, 0]);
    assert_eq!(sample.palette, Some([3, 32]));
    assert_eq!(trace[1].1.outcome, Outcome::Masked);
    assert_eq!(trace[1].1.after, observed);
}
