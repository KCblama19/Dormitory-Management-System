"""Summarize repeated measurements and generate vector figures."""
import argparse
import csv
from html import escape
import json
from math import ceil
from pathlib import Path
from statistics import mean, median, stdev


def summary(values):
    if not values:
        return {}
    ordered = sorted(values)
    return {
        "n": len(values),
        "mean": mean(values),
        "median": median(values),
        "p95": ordered[ceil(.95 * len(ordered)) - 1],
        "p99": ordered[ceil(.99 * len(ordered)) - 1],
        "sd": stdev(values) if len(values) > 1 else 0,
    }


def request_rows(document):
    groups = {}
    for row in document["rounds"]:
        key = row["scenario"], row["students"], row["clients"]
        groups.setdefault(key, []).append(row)
    for (scenario, students, clients), rounds in sorted(groups.items()):
        samples = [item for row in rounds for item in row["samples"]]
        successful = [item for item in samples if item.get("status") == 200]
        rates = [sum(item.get("status") == 200 for item in row["samples"]) / row["elapsed_s"] for row in rounds]
        entry = {
            "revision": document["revision"], "scenario": scenario, "students": students, "clients": clients,
            "attempts": len(samples), "failed": len(samples) - len(successful),
            "successful_requests_per_second": mean(rates), "throughput_sd": stdev(rates) if len(rates) > 1 else 0,
        }
        for column, field in (("latency_ms", "latency_ms"), ("queries", "queries"), ("sql_ms", "sql_client_ms")):
            entry.update({f"{stat}_{column}": value for stat, value in summary([x[field] for x in successful]).items()})
        yield entry


def svg_chart(path, title, x_label, y_label, series, *, labels=None):
    series = [(label, points) for label, points in series if points]
    if not series:
        return
    colors = ("#1d5075", "#ad491b", "#32704d", "#734683")
    x_values = sorted({x for _, points in series for x, _ in points})
    y_max = max(y for _, points in series for _, y in points) * 1.12 or 1
    left, top, width, height = 108, 70, 620, 280
    def x_pos(x):
        if labels:
            return left + width * (x_values.index(x) + .5) / len(x_values)
        return left + width * ((x - x_values[0]) / (x_values[-1] - x_values[0]) if len(x_values) > 1 else .5)
    def y_pos(y):
        return top + height * (1 - y / y_max)

    def label(x, y, value, anchor="middle", size=14):
        return (f'<text x="{x}" y="{y}" font-size="{size}" text-anchor="{anchor}">'
                f'{escape(str(value))}</text>')

    marks = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="760" height="470" viewBox="0 0 760 470" role="img">',
        f"<title>{escape(title)}</title>",
        '<rect width="100%" height="100%" fill="white"/>',
        '<g font-family="Arial, sans-serif" fill="#152536">',
        label(380, 34, title, size=21),
    ]
    for tick in range(6):
        level = y_max * tick / 5
        y = y_pos(level)
        marks.append(f'<path d="M {left} {y} h {width}" stroke="#d6dee7"/>')
        marks.append(label(left - 12, y + 5, f"{level:.3g}", "end"))
    marks.append(f'<path d="M {left} {top} v {height} h {width}" fill="none" stroke="#49596a"/>')
    for x in x_values:
        marks.append(label(x_pos(x), top + height + 23, labels[x] if labels else x, size=12 if labels else 14))
    marks.append(label(left + width / 2, top + height + 52, x_label))
    marks.append(f'<g transform="translate(28 {top + height / 2}) rotate(-90)">{label(0,0,y_label)}</g>')
    for index, (name, points) in enumerate(series):
        color = colors[index % len(colors)]
        coords = " ".join(f"{x_pos(x):.2f},{y_pos(y):.2f}" for x, y in sorted(points))
        if labels is None:
            marks.append(f'<polyline points="{coords}" stroke="{color}" stroke-width="2.4" fill="none"/>')
        marks.extend(f'<circle cx="{x_pos(x):.2f}" cy="{y_pos(y):.2f}" r="4.2" fill="{color}"/>'
                     for x, y in points)
        x = 111 + index * 190
        marks.append(f'<path d="M {x} 433 h 20" stroke="{color}" stroke-width="3"/>')
        marks.append(label(x + 26, 438, name, "start"))
    marks.append("</g></svg>")
    path.write_text("\n".join(marks) + "\n", encoding="utf-8")



def contention_estimates(group):
    """Integrate observed wait flags between polls; short waits may be missed."""
    estimates = []
    for row in group:
        observations = row.get("lock_samples", [])
        for index, attempt in enumerate(row.get("attempts", [])):
            if not attempt:
                continue
            estimate = sum(
                (later["time_ms"] - earlier["time_ms"]) * (
                    int(index in earlier["clients_waiting"]) + int(index in later["clients_waiting"])
                ) / 2
                for earlier, later in zip(observations, observations[1:])
            )
            estimates.append(estimate)
    return estimates


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--results", nargs="+", type=Path, required=True)
    parser.add_argument("--operations", type=Path)
    parser.add_argument("--contention", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    documents = [json.loads(path.read_text(encoding="utf-8")) for path in args.results]
    rows = [row for doc in documents for row in request_rows(doc)]
    fields = list(dict.fromkeys(field for row in rows for field in row))
    with (args.output / "request-summary.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    if not rows:
        return
    largest = max(row["students"] for row in rows)
    for filename, title, x_label, y_label, metric, concurrent in (
        ("roster-latency", "Allocation roster latency by dataset size", "Scoped students", "Median latency (ms)",
         "median_latency_ms", False),
        ("query-count", "SQL statements per allocation roster request", "Scoped students", "Median query count",
         "median_queries", False),
        ("concurrency-throughput", f"Roster throughput at {largest} scoped students", "Concurrent clients",
         "Successful requests per second", "successful_requests_per_second", True),
        ("concurrency-p95", f"Roster tail latency at {largest} scoped students", "Concurrent clients", "p95 latency (ms)",
         "p95_latency_ms", True),
    ):
        axis = "clients" if concurrent else "students"
        svg_chart(args.output / f"{filename}.svg", title, x_label, y_label, [
            (doc["revision"], [(row[axis], row[metric]) for row in rows if metric in row
             and row["revision"] == doc["revision"] and row["scenario"] == "first_page"
             and (row["students"] == largest if concurrent else row["clients"] == 1)])
            for doc in documents
        ])
    plan_series = []
    for doc in documents:
        sizes = sorted({item["students"] for item in doc["plans"]})
        points = []
        for size in sizes:
            times = [item["plan"]["Execution Time"] for item in doc["plans"] if item["students"] == size
                     and item["scenario"] == "first_page" and not item["diagnostic"] and "plan" in item]
            if times:
                points.append((size, median(times)))
        plan_series.append((doc["revision"], points))
    svg_chart(args.output / "query-execution.svg", "PostgreSQL roster page query", "Scoped students",
              "Median execution time (ms)", plan_series)
    if args.operations:
        operations = json.loads(args.operations.read_text(encoding="utf-8"))
        valid = [item for item in operations["import"] if not item["warmup"]
                 and item["outcomes"] == {"created": item["rows"]}]
        svg_chart(args.output / "bulk-import.svg", "Identity-only student import", "Rows per batch", "Median batch time (ms)",
                  [("Import service", [(size, median(item["elapsed_ms"] for item in valid if item["rows"] == size))
                                       for size in sorted({item["rows"] for item in valid})])])


    if args.contention:
        group_names = {
            "test_two_solo_submissions_for_the_same_bed_do_not_substitute": "Solo booking",
            "test_last_acceptance_competes_with_solo_and_admin_for_same_room": "Mixed booking",
            "test_competing_direct_transfers_reserve_the_exact_bed_once": "Direct transfer",
            "test_transfer_approval_and_allocation_contend_for_exact_destination": "Transfer / allocation",
        }
        data = json.loads(args.contention.read_text(encoding="utf-8"))["results"]
        waits, conflicts, race_summary = [], [], []
        labels = {}
        for index, (scenario, name) in enumerate(group_names.items()):
            group = [row for row in data if row["scenario"] == scenario and row["assertions_passed"]]
            observations = [sample for row in group for sample in row.get("lock_samples", [])]
            attempts = [sample for row in group for sample in row.get("attempts", []) if sample]
            if observations and attempts:
                race_summary.append({
                    "scenario": name, "repeats": len(group), "attempts": len(attempts),
                    "conflict_error": sum(item["outcome"] == "expected_conflict" for item in attempts),
                    "positive_lock_polls": sum(bool(item["clients_waiting"]) for item in observations),
                    "lock_polls": len(observations),
                    **{f"{key}_estimated_lock_wait_ms": value
                       for key, value in summary(contention_estimates(group)).items()},
                    **{f"{key}_service_ms": value
                       for key, value in summary([item["operation_ms"] for item in attempts]).items()},
                })
                labels[index] = name
                waits.append((index, 100 * mean(bool(item["clients_waiting"]) for item in observations)))
                conflicts.append((index, 100 * mean(item["outcome"] == "expected_conflict" for item in attempts)))
        if race_summary:
            with (args.output / "contention-summary.csv").open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=list(race_summary[0]))
                writer.writeheader()
                writer.writerows(race_summary)
        svg_chart(args.output / "transaction-contention.svg", "Transaction contention in exact-bed race fixtures",
                  "Concurrent scenario", "Share of observations or attempts (%)",
                  [("Lock observed", waits), ("ConflictError", conflicts)], labels=labels)


if __name__ == "__main__":
    main()
