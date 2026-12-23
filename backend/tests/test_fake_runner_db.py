"""The stand-in database (backend/tests/fake_runner_db.py) is shared by tests where one thread plays the person or the runner while the server works on another, so each of its operations has to be
one step, as it is in Mongo."""
import threading

from backend.tests.fake_runner_db import FakeDB


def test_a_write_from_another_thread_waits_until_a_read_has_finished_copying():
    jobs = FakeDB()["jobs"]
    writers = []

    class WritesWhileCopied:
        """Starts a write on another thread from the middle of a copy of its own document: the collision a busy machine only sometimes makes (CI, 2026-12-23: "dictionary changed size during iteration")."""

        def __deepcopy__(self, memo):
            writer = threading.Thread(target=jobs.update_one, args=({"_id": "a"}, {"$set": {"added": 1}}))
            writer.start()
            writer.join(0.3)
            writers.append(writer)
            return "copied"

    jobs.docs["a"] = {"_id": "a", "first": WritesWhileCopied(), "after": 1}      # put in place directly: insert_one would copy it
    assert jobs.find_one({"_id": "a"}) == {"_id": "a", "first": "copied", "after": 1}
    writers[0].join(5)
    assert jobs.docs["a"]["added"] == 1
