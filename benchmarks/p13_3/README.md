# P13.3 reproducible evaluation

Use a fresh, loopback-only PostgreSQL cluster with an unused nondefault port, a dedicated role and an empty database named campusdorm_benchmark. A separate cluster is required because Django creates and drops additional test databases. The examples below use PowerShell 7, PostgreSQL 18 binaries on PATH and the repository virtual environment. Keep PostgreSQL logs and this cluster in a disposable directory. Configure local password authentication if the machine is shared.

```powershell
$env:BENCH_DB_PORT = '55484'
$env:BENCH_DB_USER = 'benchmark'
$env:BENCH_DB_PASSWORD = 'disposable'
initdb -D ../p13-cluster -U benchmark -W --auth=scram-sha-256 --encoding=UTF8 --no-locale
pg_ctl -D ../p13-cluster -l ../p13-postgres.log -o "-h 127.0.0.1 -p $env:BENCH_DB_PORT" -w start
createdb -h 127.0.0.1 -p $env:BENCH_DB_PORT -U benchmark -W campusdorm_benchmark
```

Keep this benchmark directory outside the source trees so the same scripts can run against baseline 9781582 and the revision that includes this README. Use a Git archive or existing scratch checkout for the baseline. Set bench to the absolute path of the exported benchmark scripts. From the source root for each revision, point PYTHONPATH to that source root and the exported scripts. Use the host's path-list delimiter. Use the same virtual environment for both revisions and set result to an absolute output directory outside both source trees.

```powershell
$env:PYTHONPATH = "$PWD;$bench"
python manage.py migrate --settings=benchmark_settings --noinput
python "$bench/roster.py" --create-fixtures --sizes 110 300 900 --clients 1 2 4 --samples 5 --warmups 1 --repeats 3 --seed 133 --revision 9781582 --output "$result/baseline.json"
```

Start with the baseline source. After its run completes, stop and restart the same cluster to match the two phases. From the optimized source root, reset PYTHONPATH as above and leave out --create-fixtures so samples use the same rows and PostgreSQL statistics. Use the same seed and dimensions in both invocations.

```powershell
python "$bench/roster.py" --sizes 110 300 900 --clients 1 2 4 --samples 5 --warmups 1 --repeats 3 --seed 133 --revision optimized --output "$result/optimized.json"
python "$bench/operations.py" --repeats 5 --import-sizes 25 100 300 --output "$result/operations.json"
python "$bench/directory.py" --repeats 5 --history-per-student 0 1 3 --output "$result/directory.json"
$env:BENCH_CONTENTION = '1'
python "$bench/contention.py" --repeats 5 --output "$result/contention.json"
Remove-Item Env:BENCH_CONTENTION
python manage.py check --settings=benchmark_settings
python manage.py makemigrations --check --dry-run --settings=benchmark_settings
python manage.py test --settings=benchmark_settings --noinput
python "$bench/charts.py" --results "$result/baseline.json" "$result/optimized.json" --operations "$result/operations.json" --contention "$result/contention.json" --output "$result/figures"
pg_ctl -D ../p13-cluster -m fast -w stop
```

The benchmark settings suppress the repository dotenv loader, fix the database name and use explicit loopback connection settings. The test-only password hasher shortens fixture setup and affects import costs. The account shown in the browser verification is fictional. Do not point these scripts at an existing database. Seeded rows reproduce sizes, values, intervals and insertion order. Database-generated identifiers and wall-clock timestamps may vary.

Use sized scopes that fit the host. The fixture builder assigns deterministic fictional placement histories and distinct buildings, with at least two campuses in the default three-size setup. Roster requests authenticate before timing, and use independent database connections under concurrency. Executed PostgreSQL plans and settings are stored under plans in each roster JSON. Use the raw directory, operations and contention files for evidence outside the roster. All figure inputs come from actual runs.

See the [experimental methodology](../../docs/research/CAMPUSDORM_EXPERIMENTAL_METHODOLOGY.md) for detailed workload definitions and the [performance evaluation](../../docs/research/CAMPUSDORM_PERFORMANCE_EVALUATION.md) for reported results.
