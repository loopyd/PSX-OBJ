from unittest import TestCase

from scripts.compare_ticks import compare


class TickTests(TestCase):
    def test_transient(self):
        samples = [
            {
                "joint.1.translation.x": x,
                "point.0.delta.y": x / 2,
                "camera.zoom": 8,
                "light.r": x,
                "event.3.count": int(x >= 3),
            }
            for x in range(6)
        ]
        limits = dict.fromkeys(samples[0], 0.0)
        limits["joint.1.translation.x"] = 0.01
        for name in limits:
            actual = [dict(frame) for frame in samples]
            actual[3][name] += 1
            self.assertEqual(
                compare(samples, actual, limits),
                dict(
                    status="different",
                    tick=3,
                    channel=name,
                    expected=samples[3][name],
                    observed=actual[3][name],
                    tolerance=limits[name],
                ),
            )
        self.assertEqual(compare(samples, samples, limits)["status"], "pass")
        with self.assertRaises(ValueError):
            compare(samples, samples[:-1], limits)
