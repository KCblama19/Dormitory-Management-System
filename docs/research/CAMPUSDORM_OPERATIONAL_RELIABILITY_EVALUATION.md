# CampusDorm operational reliability evaluation

Published in 95eba4d, this evaluation supplements the [P13.3 performance study](CAMPUSDORM_PERFORMANCE_EVALUATION.md). It used PostgreSQL 18.6 on Windows with ordinary JIT and nested-loop settings, the pinned Python requirements, the benchmark's 15-second statement timeout and its test-only password hasher. Every account, roster row, reservation and credential envelope was synthetic.

## Worker faults and recovery

An independent worker subprocess processed each two-row job. The experiment paused it before claiming a job, or after the second row's identity and credential writes but before that row's transaction could commit. A second invocation tried to process the same batch while the first worker held the job lock. The parent either terminated the process or terminated its actual PostgreSQL session. The recovery time measures the next targeted worker invocation through completion, excluding fault detection and service-manager delays.

| Fault | Rows committed at interruption | Row attempts across both runs | Contender duration | Recovery duration | Final rows, accounts and encrypted envelopes |
| --- | ---: | ---: | ---: | ---: | --- |
| Process termination before claiming | 0 | 2 | — | 328 ms | 2 each |
| Process termination during the second row | 1 | 3 | 47 ms | 297 ms | 2 each |
| PostgreSQL session termination during the second row | 1 | 3 | 172 ms | 204 ms | 2 each |

Contending workers committed zero additional rows while the first worker held the lock. All three jobs completed after restart, with zero observed duplicate student records, lost jobs or inconsistent row, account and envelope counts. The uncommitted second row disappeared after interruption. The first row survived. There is no separate broker acknowledgement after commit. A restart selects remaining valid rows from the same transactionally recorded state, including when the process exits before emitting its operational progress log.

In an additional synthetic run, the continuous worker received SIGTERM after the first row's protected writes, committed that row and stopped. A targeted restart completed the second row. Authenticated Chrome also observed a reviewed import transition to Queued, one created row after separate worker execution, a stale-processing fixture showing its last committed progress, and successful readiness on the disposable database. These observations complement the controlled interruption timings.

The worker's default quantum is 25 rows. Session advisory locks prevent concurrent managed claims for a batch quantum, while row transactions verify the original confirmer, stored configuration digest, revision and row plan. Expected validation/conflict errors become failed rows; authority loss pauses work, transient database errors back off, and unexpected or configuration failures stop for review. The durable PostgreSQL queue avoids a second broker acknowledgment. Shared authentication budgets require two small indexed writes to eligible POSTs and a reachable database.

## Scheduled work, artifact safety and probes

Two housing runs against the same reservation took 78 ms and 16 ms. The first expired one reservation after the campus-local grace deadline. The second preserved its expired state and neither recorded physical check-in. Two private-artifact cleanup runs removed an expired upload and an expired terminal batch payload and envelope while preserving the active job's payload and envelope. The envelope's expiry still prevented delivery.

The PostgreSQL-backed health test connected successfully, checked a real connection refusal on a bound non-listening TCP port, and restored the ordinary connection. Readiness returned 200, 503 and 200. Liveness remained at 200 during the refusal. The shared authentication test used independent PostgreSQL connections and fresh HTTP clients. Sixteen POSTs for the same source and identifier reached form validation, the next two received 429, and changing untrusted forwarding headers did not create fresh budgets. A separate synthetic claim replay received 429 on temporary credential attempt 13, DOB attempt 16 and password-setup attempt 16 across fresh client sessions. An injected authentication-store error returned a generic 503. The maintenance overlap test held a lifecycle advisory lock from another PostgreSQL connection while the scheduler ran.

The faults were deliberately placed at specific transaction boundaries. The results cover a PostgreSQL session loss, expected application process loss, and an unavailable probe connection. They are single-host results with short jobs. They do not establish performance under a sustained backlog, network partition, operating-system crash or PostgreSQL failover.

## Reproduction

From the repository root, start a fresh loopback-only cluster as described in the [P13.3 benchmark guide](../../benchmarks/p13_3/README.md). Use a dedicated nondefault port and disposable benchmark role. Create an empty database named `campusdorm_reliability`. The harness rejects a database that already contains application fixtures. It generates a synthetic key for its worker subprocesses and reports aggregate results.

```powershell
$env:BENCH_DB_PORT = '55490'
$env:BENCH_DB_USER = 'benchmark'
$env:BENCH_DB_PASSWORD = 'disposable'
createdb -h 127.0.0.1 -p $env:BENCH_DB_PORT -U $env:BENCH_DB_USER campusdorm_reliability
.\venv\Scripts\python.exe manage.py migrate --settings=benchmarks.p13_4.reliability_settings --noinput
.\venv\Scripts\python.exe -m benchmarks.p13_4.evaluate
.\venv\Scripts\python.exe manage.py test config.test_operations --settings=benchmarks.p13_3.benchmark_settings --noinput
```
