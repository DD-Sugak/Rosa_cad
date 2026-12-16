"""Quick analytic checks for the ROSA CAD solver. Run: python -m unittest."""
import unittest
from solver import RosaSolver, solve_gaussian


class SolverAnalyticTests(unittest.TestCase):
    def project(self, q=0.0, end_force=1000.0, right_support=False):
        return {
            "rods": [{"L": 2.0, "A": 0.01, "E": 200e9,
                     "sigma": 250e6, "q": q}],
            "nodes": [{"F": 0.0, "support": True},
                      {"F": end_force, "support": right_support}],
        }

    def test_axial_force_displacement(self):
        result = RosaSolver(self.project()).solve()
        self.assertAlmostEqual(result["deltas"][1], 1e-6, places=14)
        self.assertAlmostEqual(result["reactions"][0], -1000.0, places=8)

    def test_uniform_load_free_end(self):
        result = RosaSolver(self.project(q=100, end_force=0)).solve()
        self.assertAlmostEqual(result["deltas"][1], 1e-7, places=14)
        self.assertAlmostEqual(result["reactions"][0], -200.0, places=8)

    def test_uniform_load_fixed_both_ends_equilibrium(self):
        result = RosaSolver(self.project(q=100, end_force=0, right_support=True)).solve()
        self.assertEqual(result["deltas"], [0.0, 0.0])
        self.assertAlmostEqual(sum(result["reactions"]), -200.0, places=8)

    def test_reference_task_two_rods_fixed_both_ends(self):
        """Reference task: L=(3,2), A=(2,3), E=1, F_middle=26, q=0."""
        project = {
            "rods": [
                {"L": 3.0, "A": 2.0, "E": 1.0, "sigma": 1e9, "q": 0.0},
                {"L": 2.0, "A": 3.0, "E": 1.0, "sigma": 1e9, "q": 0.0},
            ],
            "nodes": [
                {"F": 0.0, "support": True},
                {"F": 26.0, "support": False},
                {"F": 0.0, "support": True},
            ],
        }
        result = RosaSolver(project).solve()
        self.assertAlmostEqual(result["deltas"][1], 12.0, places=12)
        self.assertAlmostEqual(result["rods"][0]["N0"], 8.0, places=12)
        self.assertAlmostEqual(result["rods"][1]["N0"], -18.0, places=12)
        self.assertAlmostEqual(result["reactions"][0], -8.0, places=12)
        self.assertAlmostEqual(result["reactions"][2], -18.0, places=12)

    def test_section_rejects_invalid_rod_index(self):
        solver = RosaSolver(self.project())
        result = solver.solve()
        with self.assertRaises(ValueError):
            solver.eval_section(3, 0.5, result["deltas"])
        with self.assertRaises(ValueError):
            solver.eval_section(0, float("nan"), result["deltas"])

    def test_scaled_gaussian(self):
        x = solve_gaussian([[1e-20, 0.0], [0.0, 1e20]], [2e-20, 3e20])
        self.assertAlmostEqual(x[0], 2.0)
        self.assertAlmostEqual(x[1], 3.0)


if __name__ == "__main__":
    unittest.main()
