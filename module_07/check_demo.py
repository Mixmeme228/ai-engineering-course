"""Exercise both demo tasks and a refusal on the local training data."""
from tool_use_native import DEMO_TASKS, TICKETS_FILE, run_agent

if __name__ == "__main__":
    for task, approved in [(DEMO_TASKS[0], True), (DEMO_TASKS[1], False), (DEMO_TASKS[0], False)]:
        before = TICKETS_FILE.read_bytes() if TICKETS_FILE.exists() else b""
        print("Тестовое подтверждение:", approved)
        answer, stats = run_agent(task, confirm=lambda *_: approved)
        print(stats)
        after = TICKETS_FILE.read_bytes() if TICKETS_FILE.exists() else b""
        assert (after != before) == approved
        if task == DEMO_TASKS[1]:
            assert "REGL-GEN-01" in answer
