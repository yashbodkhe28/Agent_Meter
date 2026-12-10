import unittest

from todo import TodoList


class TodoTests(unittest.TestCase):
    def test_add_and_complete(self):
        t = TodoList()
        t.add("buy milk")
        t.complete("buy milk")
        self.assertEqual(t.pending(), [])

    def test_default_priority(self):
        t = TodoList()
        self.assertEqual(t.add("read")["priority"], "medium")

    def test_rejects_bad_priority(self):
        with self.assertRaises(ValueError):
            TodoList().add("x", priority="urgent")

    def test_by_priority(self):
        t = TodoList()
        t.add("a", priority="low")
        t.add("b", priority="high")
        t.add("c")
        self.assertEqual([i["title"] for i in t.by_priority()], ["b", "c", "a"])


if __name__ == "__main__":
    unittest.main()
