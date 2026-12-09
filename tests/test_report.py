import threading

from reviewer.report import LlmCall, RunReport, UsageMeter, write_run_report


def test_meter_threads():
    meter = UsageMeter()

    def work(i):
        for j in range(25):
            meter.record(LlmCall(stage="understand" if j % 2 else "judge",
                                 model="m-b" if i % 2 else "m-a",
                                 input_tokens=10, output_tokens=2, cost_usd=0.01,
                                 refused=(i == 0 and j == 0)))

    threads = [threading.Thread(target=work, args=(i,)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    tot = meter.totals()
    assert tot.calls == 100 and tot.input_tokens == 1000 and tot.output_tokens == 200
    assert abs(tot.cost_usd - 1.0) < 1e-9 and tot.refusals == 1 and sum(tot.refusals_by.values()) == 1
    assert tot.models == ["m-a", "m-b"]
    by = meter.by_stage()
    assert list(by) == ["judge", "understand"]
    assert by["judge"].calls + by["understand"].calls == 100


def test_write_run_report(tmp_path):
    r = RunReport(paper_id="p", reviewer_version="0", python="3", platform="x",
                  options={}, started_at="t")
    path = write_run_report(r, tmp_path)
    assert RunReport.model_validate_json(path.read_text()) == r
