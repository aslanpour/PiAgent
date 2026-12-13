import unittest
from unittest.mock import patch

from piagent_test_support import load_agent


def function(owner="owner", replicas=2, cpu="500m"):
    return [[owner, "app"], [], [1, replicas, "100m", cpu]]


class RandomPlannerCapacityTests(unittest.TestCase):
    def setUp(self):
        self.agent = load_agent()

    def test_insufficient_capacity_fails_instead_of_retrying_forever(self):
        workers = [["owner", "127.0.0.1", 100, 999]]
        with patch.object(
            self.agent.random, "randint", side_effect=[0] * 20
        ) as randint:
            with self.assertRaisesRegex(ValueError, "owner-app.*1000"):
                self.agent.scheduler_planner_random(workers, [function()], False)
        self.assertEqual(workers[0][3], 999)
        self.assertEqual(randint.call_count, 0)

    def test_only_workers_with_capacity_are_considered(self):
        workers = [["owner", "127.0.0.1", 100, 999], ["fit", "127.0.0.2", 100, 1000]]
        with patch.object(self.agent.random, "randint", side_effect=[0] * 20):
            result_workers, functions = self.agent.scheduler_planner_random(
                workers, [function()], False
            )
        self.assertEqual([host[0] for host in functions[0][1]], ["fit", "fit"])
        self.assertEqual([worker[3] for worker in result_workers], [999, 0])
        self.assertEqual([host[3] for host in functions[0][1]], [500, 0])

    def test_worker_capacity_is_rechecked_after_each_placement(self):
        workers = [["owner", "127.0.0.1", 100, 1000], ["other", "127.0.0.2", 100, 1000]]
        with patch.object(self.agent.random, "randint", side_effect=[0] * 20):
            _, functions = self.agent.scheduler_planner_random(
                workers, [function(), function()], False
            )
        self.assertEqual({f[1][0][0] for f in functions}, {"owner", "other"})
        self.assertEqual([worker[3] for worker in workers], [0, 0])

    def test_valid_single_worker_placement_keeps_replica_snapshots(self):
        workers = [["owner", "127.0.0.1", 100, 1200]]
        _, functions = self.agent.scheduler_planner_random(workers, [function()], False)
        self.assertEqual([host[3] for host in functions[0][1]], [700, 200])
        self.assertEqual(workers[0][3], 200)
        self.assertIsNot(functions[0][1][0], workers[0])

    def test_empty_function_list_is_a_noop(self):
        workers = [["owner", "127.0.0.1", 100, 1000]]
        self.assertEqual(
            self.agent.scheduler_planner_random(workers, [], False), (workers, [])
        )


if __name__ == "__main__":
    unittest.main()
