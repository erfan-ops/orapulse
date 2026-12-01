# OraPulse Server Monitoring and ASM Storage -- Technical Design

**Status:** Proposed design. Not implemented. No application source, migration, package, OS account, or server configuration was changed by this document.
**Date:** 2026-12-01
**Scope:** Operating-system and server metrics, Linux storage and filesystem accounting, Oracle storage-path discovery, and Oracle ASM monitoring.
**Review status:** Ready for architecture and security review before development starts.

## 1. Purpose, scope, and non-goals

OraPulse currently monitors Oracle database performance and tablespace usage. This design adds two independent monitoring domains:

1. **Server monitoring** -- CPU, memory, filesystems, physical and logical storage, disk I/O, network, system identity, and server availability.
2. **ASM storage monitoring** -- ASM disk groups, member disks, capacity, usable headroom, rebalance operations, clients, attributes, and health.

The design treats a server as a first-class monitoring target. A server is not an attribute of a database connection. One server may host zero, one, or many Oracle databases and zero or one ASM instance (plus RAC variants later).

### Non-goals

- No arbitrary remote command execution or user-supplied SQL.
- No target DDL, DML, grants, session termination, or package installation by OraPulse.
- No root collector as the default design. Root is only considered behind a narrowly scoped, reviewed helper for optional storage health.
- No AWR, ASH, DBA_HIST, Diagnostics Pack, or Tuning Pack dependency.
- No Windows monitoring in the first implementation. The OS probe is Linux-first; Windows support is a separate design.
- No claim of RAC support until GV$ handling, INST_ID dimensions, cluster identity, and live verification exist.
- No replacement of the existing Oracle metric collector or dashboard. Server and ASM collection reuse its process, scheduling, persistence, and security patterns.

### Terminology

| Term | Meaning in this design |
|---|---|
| Monitoring target | A configured thing from which OraPulse collects. Server targets and database targets are separate registries. |
| Server / host | A Linux machine, virtual machine, or physical node identified by a stable machine fingerprint. It owns OS metrics and storage inventory. |
| Oracle database | The database identified by DBID/name. It is reached through one or more service endpoints. |
| Oracle instance | A running Oracle instance identified by instance name, instance number, and startup identity. The current code stores one latest identity per database target. |
| Database target | The existing MonitoredTarget row: a host/port/service endpoint plus an Oracle monitoring user. |
| ASM instance | An ASM instance that owns or presents disk groups. It may be reachable directly or queried through a database instance. |
| ASM disk group | A logical ASM storage pool with raw capacity, free capacity, usable file headroom, redundancy type, and member disks. |
| Collection group | A fixed scheduler unit such as cpu, memory, filesystem, asm_diskgroup, or asm_operation. |
| Inventory | Current configuration and topology: servers, interfaces, devices, mount points, disk groups, disks, clients. Updated in place. |
| Metric sample | A timestamped scalar observation used for history and charts. Static metadata is referenced by ID, not duplicated. |
| Capability | A fixed probe/query result indicating available, unavailable, permission denied, unsupported, timeout, or unreachable. |

## 2. Existing OraPulse architecture summary

The following summary was verified against the current repository source and documentation, not only against prose.

### 2.1 Process and storage boundaries

| Component | Current behavior |
|---|---|
| API | Synchronous FastAPI application. Routes are normal def functions. It never starts collection, a scheduler, or alerts. |
| Collector | Separate `orapulse-collector` process. It holds a singleton central lease, discovers enabled database targets, and runs fixed read-only Oracle queries. |
| Central store | Oracle application schema owned by the `orapulse` identity. SQLAlchemy 2.x models and Alembic migrations. Monitored targets are read-only sources. |
| Frontend | React 19, TypeScript, Vite, TanStack Query, React Router, and ECharts. It reads persisted API data and does not contact targets. |
| Deployment | Oracle Linux server running API, collector, and static frontend through systemd user services or wrapper scripts. The collector host reaches targets over the network. |

### 2.2 Existing target model

`op_targets` is a database service endpoint, not a host. It stores display name, host, port, service name, username, encrypted password, authentication mode, enabled state, and timestamps. The `host` column is the Oracle listener address. It is not a server inventory record.

`op_database_identities` stores the latest database identity and a restart-sensitive instance fingerprint. It includes DBID, database name, role, open mode, Oracle version, startup time, instance name and number, `host_name` from `V$INSTANCE`, and a small host CPU summary. There is no separate server table, no machine fingerprint, and no OS metric history.

The current identity query is fixed in `backend/src/orapulse/oracle/metrics.py` and reads `V$DATABASE`, `V$INSTANCE`, and `V$VERSION`. The current host CPU source is `V$OSSTAT`; it is an Oracle-observed OS counter, not an OS collection subsystem.

### 2.3 Existing collection groups and persistence

| Group | Default interval | Current source examples |
|---|---:|---|
| identity | 30 s | V$DATABASE, V$INSTANCE, V$VERSION |
| sessions | 15 s | V$SESSION, V$RESOURCE_LIMIT |
| workload | 20 s | V$SYSSTAT, V$OSSTAT |
| waits | 45 s | V$SYSTEM_WAIT_CLASS |
| memory | 60 s | V$SGA, V$PGASTAT |
| storage | 300 s | DBA_TABLESPACE_USAGE_METRICS, DBA_TABLESPACES, V$TEMP_SPACE_HEADER |
| top_sql | 60 s | V$SQLSTATS |

The collector persists `op_collection_runs`, `op_collection_schedules`, `op_metric_samples`, typed session/tablespace/top-SQL samples, `op_target_capabilities`, and `op_database_identities`. Cumulative counters are stored raw; derived rates require a stable instance fingerprint and a non-decreasing counter. Missing or denied data is absent, never a fabricated zero.

### 2.4 Existing storage coverage

The current storage group covers Oracle tablespace used and capacity bytes, plus observed temporary tablespace usage. It does not cover:

- Host filesystems, mount points, inode use, or free space.
- Physical disks, LVM, multipath, or block-device topology.
- Disk I/O throughput, IOPS, latency, queue depth, or device utilization.
- Oracle datafile, redo, archive, FRA, software, or diagnostic-directory locations.
- ASM disk groups, ASM disks, attributes, clients, or rebalance operations.

A source search found no ASM, SSH, `/proc`, `diskstats`, `meminfo`, `lsblk`, `smartctl`, LVM, or multipath implementation in the backend or frontend.

### 2.5 Existing API and frontend patterns

The API is versioned under `/api/v1`. Database history uses a fixed metric catalog, bounded key/time/row limits, a stable `(sampled_at, sample_id)` cursor, and null-preserving downsampling. Fleet overview and persisted diagnostics are Admin-only; history and alerts are available to authenticated roles. Admin mutations require CSRF and an exact Origin match.

The frontend routes are `/`, `/alerts`, `/databases` (Admin), and `/databases/:databaseId`. Charts use `ChartPanel`, `MetricHistoryChart`, `RankedMetricChart`, and `chartOptions.ts`. Missing values remain gaps and are never zero-filled. The palette has stable non-cycling slots.

### 2.6 What can be reused

- The singleton collector lease and independent group schedules.
- Fixed-query, capability-aware collection and safe error categories.
- Central Oracle persistence with 32-character hexadecimal IDs, constrained INTEGER booleans, and plain `TIMESTAMP(timezone=False)` columns.
- Thin services, repositories, typed DTOs, Admin/Viewer authorization, and CSRF rules.
- Bounded pagination, retention, and frontend chart/state patterns.

### 2.7 What must not be reused blindly

- A database target ID must not be overloaded as a server ID.
- Oracle target SQL and OS probe command execution must remain separate boundaries.
- Oracle `V$OSSTAT` must not be presented as full server monitoring.
- ASM disk-group capacity must not be summed with filesystem or physical-device capacity.
- A hostname or Oracle `host_name` must not be used as the permanent server identity key.

## 3. Design principles

1. **Server identity is independent.** A server is registered and collected once, even when many databases share it.
2. **Least privilege by default.** The normal OS probe runs as an unprivileged account and reads world-readable kernel interfaces. Root is optional and narrow.
3. **Fixed commands, fixed SQL.** Remote command identifiers and Oracle statements are compile-time constants. User input cannot become a shell command or SQL text.
4. **Accurate storage accounting.** Filesystems, block devices, LVM layers, multipath paths, Oracle files, and ASM groups are separate layers. The UI must not add them together.
5. **Inventory is not time series.** Static names, paths, models, and topology are stored as current inventory. Historical samples reference stable entity IDs and contain only observations.
6. **Missing data is explicit.** Permission denied, unsupported, absent, timeout, parse failure, and stale are distinct states. None becomes zero.
7. **Collection cannot interfere with Oracle collection.** Server probes use separate executors, semaphores, timeouts, and backoff. A hung SSH probe must not starve database collection.
8. **All timestamps are UTC-naive in the central schema.** Source wall time and monotonic time are retained as metadata for rate validity and skew detection.


## 4. Recommended server monitoring architecture

### 4.1 Decision summary

The recommended first implementation is a **hybrid pull architecture**:

- **OS and storage:** the existing central collector opens a dedicated SSH connection to each registered server and invokes one fixed, non-interactive probe profile. The probe is a stateless one-shot program, not a long-running agent.
- **Oracle database and ASM:** the collector uses the existing target connection manager and fixed read-only SQL. No OS command is used for Oracle data.
- **ASM preferred path:** query ASM views through the database instance with a least-privilege database user. If the environment does not expose the required ASM rows through that instance, an explicitly reviewed direct ASM target is an optional fallback.
- **Process model:** the existing single active collector remains the scheduler and lease owner. Server work gets a separate executor, semaphores, deadlines, and backoff so SSH latency cannot starve Oracle collection.
- **Optional scale path:** a push agent can replace SSH later without changing the server identity, metric catalog, API, or data model.

This choice minimizes new inbound network exposure, avoids central-database credentials on monitored hosts, and does not require an Oracle client or agent runtime on every server.

### 4.2 Entity relationships

```mermaid
flowchart TB
  Server[Server / Host]
  DB[(Oracle database)]
  Instance[Oracle instance]
  Target[Database target endpoint]
  ASM[ASM instance]
  DG[ASM disk group]
  AD[ASM disk]
  FS[Filesystem mount]
  Dev[Storage device / LVM / multipath]
  Iface[Network interface]

  Server -->|0..* database targets| Target
  Target -->|connects to| DB
  DB -->|one current identity| Instance
  Server -->|0..1 phase 1; 1..* RAC later| ASM
  ASM -->|presents| DG
  DG -->|contains| AD
  Server -->|owns| Iface
  Server -->|owns| Dev
  Dev -->|backs| FS
  DB -->|uses through clients| DG
```

| Relationship | Cardinality and ownership |
|---|---|
| Server -> database target | One server may have many database targets. A target may be unassociated until verified. The server is the collection unit for OS metrics. |
| Server -> Oracle instance | A server can host multiple instances. The current code stores one latest instance identity per database target; a normalized instance table is a later RAC step. |
| Server -> ASM instance | Zero or one in the initial single-instance model. Each RAC node has its own ASM instance; cluster-wide deduplication is deferred. |
| ASM instance -> disk group | A disk group is owned by an ASM instance or cluster, not by a database. |
| Disk group -> ASM disk | A disk belongs to exactly one disk group and one failure group. |
| Database -> disk group | Many-to-many, discovered through `V$ASM_CLIENT`, database files, or configuration. This is a usage relationship, not ownership. |
| Server -> filesystem/device | A server owns current topology. The same capacity must not be counted at multiple layers. |

The central rule is: **collect OS metrics once per server and Oracle/ASM metrics once per Oracle or ASM target.** Multiple databases on one host never duplicate CPU, memory, filesystem, or physical-disk samples.

### 4.3 Collection approach selection

**OS probe over SSH**

The collector invokes a single fixed profile per interval, for example `--profile fast`, `--profile io`, `--profile storage`, or `--profile inventory`. The remote side is a root-owned executable with a small allowlist. It ignores `SSH_ORIGINAL_COMMAND` or accepts only a fixed profile token. It never evaluates shell fragments from OraPulse.

Profiles batch related reads to reduce SSH session overhead:

| Profile | Main inputs | Typical outputs |
|---|---|---|
| fast | `/proc/stat`, `/proc/meminfo`, `/proc/vmstat`, `/proc/loadavg`, `/proc/uptime`, `/proc/net/dev`, `/sys/class/net` | CPU, memory, swap, network, uptime, clock metadata |
| io | `/proc/diskstats`, `/sys/block` queue state | Disk I/O rates, queue depth, utilization |
| storage | `/proc/self/mountinfo`, `statvfs`, `/sys/block`, `lsblk` | Filesystem capacity/inodes, current topology changes |
| inventory | `/etc/os-release`, kernel, timezone, `/sys/block`, `lsblk`, optional LVM/multipath/SMART | Server identity and current storage inventory |
| health | Optional smartctl/nvme wrapper | SMART/NVMe health and device temperature |

Each profile returns one versioned JSON document. The collector rejects malformed, oversized, unexpected, or out-of-range output. A partial permission failure is a capability result, not a failed whole probe.

**Oracle storage and ASM**

The collector uses fixed SQL through the existing bounded connection manager. ASM mode A queries the database instance with the monitoring user. ASM mode B is a separate, optional ASM target with higher privilege. No OS `asmcmd`, `sqlplus`, or `/dev` access is required.

### 4.4 Collection data flow

```mermaid
sequenceDiagram
  participant S as Collector scheduler
  participant L as Central lease
  participant M as Server probe manager
  participant H as Monitored server
  participant O as Oracle target / ASM
  participant C as Central schema

  S->>L: acquire or renew lease
  S->>C: discover due server and database groups
  S->>M: dispatch fixed server profile
  M->>H: SSH key auth, pinned host key, no shell
  H-->>M: versioned JSON + source clock
  M-->>S: normalized observations + capability states
  S->>O: fixed read-only Oracle/ASM SQL (separate pool)
  O-->>S: bounded rows
  S->>C: runs, schedules, samples, inventory, capabilities
```

The API never contacts a server and never opens SSH. It reads only the central schema. This preserves the existing property that dashboard latency is independent of target reachability.

### 4.5 Recommended deployment model

```text
Browser --HTTPS--> API --SQL--> Central Oracle schema
                         ^
                         |
Collector process -------+
  |-- SSH/TCP 22 (outbound) --> server probe on each monitored host
  |-- Oracle 1521 (outbound) --> database targets
  |-- Oracle 1521 (optional) --> ASM targets

Monitored servers do not initiate connections to OraPulse.
```

- Run the collector on the existing OraPulse application host or a dedicated collector host with network access to monitored servers and Oracle listeners.
- Allow outbound SSH from the collector host to the server probe port. Restrict the server side to the collector source address and the dedicated account.
- Keep the server account free of interactive login. The SSH server can also enforce `ForceCommand`.
- Use the existing active/standby collector lease. A standby collector must not probe servers until it owns the lease.
- Start with a bounded fleet of 64 servers. At larger scale, move to the optional agent instead of increasing SSH concurrency without measurement.

### 4.6 Server registration, identity, and re-registration

Registration is an Admin operation:

1. Admin creates a server record with display name, address, SSH port, and account name.
2. OraPulse generates a dedicated Ed25519 keypair and returns only the public key and fingerprint.
3. Admin installs the public key in the restricted `authorized_keys` entry and records the SSH host-key fingerprint through a trusted channel.
4. Admin runs the fixed connection test. OraPulse verifies host key, account, probe version, and machine identity.
5. The server becomes eligible for scheduled collection.

The permanent central ID is a random 32-character value. The source identity uses `/etc/machine-id` (hashed before storage), `/proc/sys/kernel/random/boot_id` for boot generation, and hostname for display. A hostname change does not create a new server. A machine-id change indicates reinstall or cloning and requires Admin re-registration.

Duplicate machine-id fingerprints are rejected unless an Admin explicitly retires the old record. Do not auto-merge histories.

### 4.7 Server probe contract

The probe returns a bounded JSON document with these top-level fields:

```json
{
  "probe_version": 1,
  "profile": "fast",
  "server": {
    "hostname": "db-node-01.example.invalid",
    "machine_id_hash": "SHA256_HEX",
    "boot_id": "BOOT_ID",
    "wall_time": "2026-12-01T10:00:00.123456Z",
    "monotonic_seconds": 12345.678901
  },
  "collected": {
    "cpu": {"status": "available", "values": {}},
    "memory": {"status": "available", "values": {}},
    "network": {"status": "partial", "interfaces": []}
  },
  "capabilities": [
    {"key": "fast.cpu", "status": "available"},
    {"key": "fast.network", "status": "available"}
  ]
}
```

Rules:

- The collector caps stdout at 1 MiB, stderr at 64 KiB, and total probe duration at a configured timeout.
- Numeric values are finite and range-checked. Text is printable, stripped, and length-bounded.
- The probe reports source wall time and monotonic time. Rates use monotonic time within one boot fingerprint, not wall-clock subtraction.
- Unknown JSON fields are ignored. Missing required fields produce a parse capability failure.
- The probe never emits environment variables, command lines, credentials, or arbitrary file contents.


## 5. Architecture alternatives and trade-offs

### 5.1 Evaluation

| Criterion | SSH pull probe | Lightweight push agent | Local collector with central DB write | OS utilities only | Oracle-native only |
|---|---|---|---|---|---|
| Security | Strong if key auth, pinned host keys, forced command, no TTY, no forwarding, least privilege. | Strong with mTLS and signed packages, but adds a long-running privileged endpoint. | Weak: central schema credentials on every monitored host. | Not an architecture by itself; inherits the account and remote execution method. | Strong for Oracle data, but cannot collect OS metrics. |
| Required privileges | Unprivileged account; optional narrow root helper for SMART/LVM/multipath. | Unprivileged service account; root only for optional helpers. | Central database write privileges on every host; far broader. | Same as chosen remote execution method. | Existing database monitoring grants; direct ASM needs SYSASM/SYSDBA. |
| Installation complexity | Low: key, forced command, one probe binary/script. | High: package, service, certificate, upgrades, registration, rollback. | Medium: collector plus central DB credentials and network. | Low but limited. | Low for database-owned views, higher for direct ASM. |
| Network requirements | Collector to server SSH; no inbound to OraPulse. | Server to central API/ingress; firewall and mTLS. | Server to central Oracle listener. | Same as remote method. | Collector to Oracle listener. |
| Reliability | Good with timeouts, backoff, pinned keys, and one active collector. SSH outages are per-server. | Good with local buffering and heartbeat, but more moving parts. | Poor failure isolation and credential blast radius. | Depends on wrapper. | Good inside Oracle, but no OS view. |
| Collection overhead | One short SSH session per profile; batching keeps overhead low. | Lowest steady-state overhead; local reads and batched push. | Similar read cost, but direct DB writes from many hosts. | Minimal. | Minimal. |
| Linux compatibility | High across mainstream distributions if the probe uses proc/sys and Python stdlib only. | High if packaged per distribution and architecture. | High but requires Oracle client/runtime per host. | High for standard tools; parsing varies. | Independent of Linux distribution. |
| Windows compatibility | Deferred. OpenSSH exists, but the probe and paths are Linux-specific. | Possible with a Windows agent. | Possible but not recommended. | Different toolset. | Not relevant. |
| Maintainability | One central code path; probe version must be tracked. | Fleet upgrade and certificate lifecycle are the hard parts. | Multiple credentials and schema writers. | Fragile parsing and inconsistent versions. | Requires Oracle-specific expertise and grants. |
| Multi-server ease | Good for tens of servers; one key and one record per server. | Good at large scale once the agent lifecycle exists. | Poor. | Poor. | Not applicable to OS. |

### 5.2 Why SSH pull is the first choice

- It adds no listening service to monitored servers.
- It keeps all scheduling and persistence in the existing leased collector.
- It avoids storing central Oracle credentials on database hosts.
- It works across Oracle Linux, RHEL-compatible distributions, Debian/Ubuntu, and SUSE variants without an agent package per distribution.
- A forced command and a fixed probe make the remote attack surface much smaller than a general SSH automation account.
- A single short probe can collect many proc/sys values, so session overhead is small at the target fleet size.

### 5.3 When to switch to an agent

The agent becomes the better option when one or more of these are true:

- The fleet grows beyond roughly 100-150 servers and measured SSH concurrency or session setup becomes material.
- Monitored servers are behind NAT or a firewall that forbids collector-to-server SSH.
- Policy forbids inbound SSH accounts even with forced commands.
- Local buffering is required during central outages.
- The operator wants push-based heartbeat and signed package distribution.

The agent design must preserve the same server identity, probe schema, metric catalog, capability states, data model, and API. It should use mTLS client identity, signed packages, a dedicated service account, local retry with bounded buffering, and an explicit heartbeat. It must not receive central schema credentials.

### 5.4 Why a local collector writing directly to central Oracle is rejected

Running a collector on each monitored host and writing to the central schema would place a powerful database credential on every server. A compromise of one database host would permit writes or deletes in the central monitoring store. It also multiplies schema clients, migration compatibility problems, and connection-pool behavior. That model is rejected for the first implementation.

### 5.5 Why Oracle-native collection is not sufficient

Oracle views can reveal database files, FRA usage, ASM groups, ASM disks, and some host-observed CPU counters. They cannot provide reliable filesystem inode use, block-device queue depth, LVM topology, multipath paths, SMART health, network drops, or general OS memory accounting. Oracle-native collection is therefore a complement for Oracle-owned data, not a replacement for the OS probe.


## 6. Server and storage metric catalog

### 6.1 Catalog conventions

- Metric keys are fixed strings in a server metric catalog module. API keys are validated against this catalog.
- Dimensions are stable entity IDs, not repeated path text: `interface_id`, `device_id`, `filesystem_id`, `diskgroup_id`, `asm_disk_id`, or `operation_id`. The API joins the current inventory to return display labels.
- `gauge` means an instantaneous or derived value. `counter` means a cumulative source counter stored with its raw value and a derived per-second rate in `value`, following the existing Oracle metric convention.
- A null value means unavailable, a baseline, a reset, or an invalid rate. It never means zero.
- Every sample carries `quality`: `observed`, `derived`, `baseline`, `reset`, `permission_denied`, `unsupported`, `parse_error`, `timeout`, `unreachable`, `clock_skew`, or `identity_changed`.
- Interval values below are defaults, not hard-coded literals. They belong in validated settings and both environment templates.
- History defaults are in section 10. Inventory fields are current-state only and are not repeated in every sample.

### 6.2 CPU metrics

| Metric key | Description | Unit | Source and method | Kind | Default interval | History | Privilege |
|---|---|---|---|---|---:|---|---|
| `server.cpu.user_pct` | CPU time in user mode | percent | Delta of `user` in `/proc/stat`, normalized by total delta | gauge | 30 s | yes | none |
| `server.cpu.nice_pct` | CPU time in nice mode | percent | Delta of `nice` | gauge | 30 s | yes | none |
| `server.cpu.system_pct` | CPU time in kernel mode | percent | Delta of `system` | gauge | 30 s | yes | none |
| `server.cpu.idle_pct` | CPU idle time | percent | Delta of `idle` | gauge | 30 s | yes | none |
| `server.cpu.iowait_pct` | CPU waiting for I/O | percent | Delta of `iowait`; not idle on modern kernels | gauge | 30 s | yes | none |
| `server.cpu.irq_pct` | Hard IRQ time | percent | Delta of `irq` | gauge | 30 s | yes | none |
| `server.cpu.softirq_pct` | Soft IRQ time | percent | Delta of `softirq` | gauge | 30 s | yes | none |
| `server.cpu.steal_pct` | Hypervisor steal time, where present | percent | Delta of `steal`; absent on non-virtualized kernels without the field | gauge | 30 s | yes | none |
| `server.cpu.busy_pct` | Overall non-idle CPU | percent | `100 - idle_pct`; includes iowait; do not add to component percentages | gauge | 30 s | yes | none |
| `server.cpu.load1` | One-minute load average | load | `/proc/loadavg` field 1 | gauge | 30 s | yes | none |
| `server.cpu.load5` | Five-minute load average | load | `/proc/loadavg` field 2 | gauge | 30 s | yes | none |
| `server.cpu.load15` | Fifteen-minute load average | load | `/proc/loadavg` field 3 | gauge | 30 s | yes | none |
| `server.cpu.load1_per_core` | Normalized one-minute load | load per core | `load1 / online_cpu_count` | gauge | 30 s | yes | none |
| `server.cpu.context_switches` | Context switches per second | count/second | Delta of `ctxt` in `/proc/stat` divided by monotonic elapsed seconds | counter | 60 s | yes | none |
| `server.cpu.processes_created` | Processes created per second | count/second | Delta of `processes` divided by monotonic elapsed seconds | counter | 60 s | yes | none |
| `server.cpu.procs_running` | Runnable processes | count | `/proc/stat` `procs_running` | gauge | 30 s | yes | none |
| `server.cpu.procs_blocked` | Processes blocked on I/O | count | `/proc/stat` `procs_blocked` | gauge | 30 s | yes | none |
| `server.cpu.cores` | Online CPU count | cores | Count of `cpuN` lines in `/proc/stat`; cross-check `os.cpu_count()` | gauge | inventory | no | none |

CPU formulas and caveats:

- `guest` and `guest_nice` are already included in `user` and `nice` on Linux. Do not add them again.
- Total time is the sum of `user`, `nice`, `system`, `idle`, `iowait`, `irq`, `softirq`, and `steal`, using deltas.
- Component percentages are separate gauges. `busy_pct` is `100 - idle_pct`, so iowait is included in busy. A workload view that excludes I/O wait can be added later as a separate derived key; do not silently redefine `busy_pct`.
- Load average is a queue measure, not CPU utilization. It is shown separately and normalized per core only as an additional gauge.
- Per-core percentages are optional current diagnostics. Storing them historically multiplies cardinality and is not enabled by default.

### 6.3 Memory metrics

| Metric key | Description | Unit | Source and method | Kind | Default interval | History | Privilege |
|---|---|---|---|---|---:|---|---|
| `server.memory.total_bytes` | Total physical memory | bytes | `MemTotal` in `/proc/meminfo`, multiplied by 1024 | gauge | 60 s | yes | none |
| `server.memory.free_bytes` | Completely free memory | bytes | `MemFree` | gauge | 60 s | yes | none |
| `server.memory.available_bytes` | Kernel estimate available for new workloads | bytes | `MemAvailable`; derive only if the kernel lacks it | gauge | 60 s | yes | none |
| `server.memory.used_bytes` | Non-available memory estimate | bytes | `MemTotal - MemAvailable`; preferred utilization basis | gauge | 60 s | yes | none |
| `server.memory.used_pct` | Available-memory utilization | percent | `100 * used_bytes / total_bytes` | gauge | 60 s | yes | none |
| `server.memory.used_raw_bytes` | Raw used including reclaimable cache | bytes | `MemTotal - MemFree`; shown separately | gauge | 60 s | yes | none |
| `server.memory.cache_bytes` | Reclaimable page cache estimate | bytes | `Buffers + Cached + SReclaimable - Shmem`, not below zero | gauge | 60 s | yes | none |
| `server.memory.buffers_bytes` | Block-device buffer cache | bytes | `Buffers` | gauge | 60 s | yes | none |
| `server.memory.cached_bytes` | Page cache including shared memory | bytes | `Cached` | gauge | 60 s | yes | none |
| `server.memory.sreclaimable_bytes` | Reclaimable slab | bytes | `SReclaimable` | gauge | 60 s | yes | none |
| `server.memory.shmem_bytes` | Shared-memory and tmpfs pages | bytes | `Shmem`; subset of `Cached` | gauge | 60 s | yes | none |
| `server.memory.slab_bytes` | Kernel slab | bytes | `Slab` | gauge | 60 s | yes | none |
| `server.memory.dirty_bytes` | Dirty pages awaiting writeback | bytes | `Dirty` | gauge | 60 s | yes | none |
| `server.memory.writeback_bytes` | Pages under writeback | bytes | `Writeback` | gauge | 60 s | yes | none |
| `server.memory.page_tables_bytes` | Page-table memory | bytes | `PageTables` | gauge | 60 s | yes | none |
| `server.memory.kernel_stack_bytes` | Kernel stack memory | bytes | `KernelStack` | gauge | 60 s | yes | none |
| `server.memory.swap_total_bytes` | Total swap | bytes | `SwapTotal` | gauge | 60 s | yes | none |
| `server.memory.swap_free_bytes` | Free swap | bytes | `SwapFree` | gauge | 60 s | yes | none |
| `server.memory.swap_used_bytes` | Used swap | bytes | `SwapTotal - SwapFree` | gauge | 60 s | yes | none |
| `server.memory.swap_used_pct` | Swap utilization | percent | `100 * swap_used / swap_total`; null when swap is zero | gauge | 60 s | yes | none |
| `server.memory.swap_in_pages` | Pages swapped in per second | pages/second | Delta of `pswpin` in `/proc/vmstat` | counter | 60 s | yes | none |
| `server.memory.swap_out_pages` | Pages swapped out per second | pages/second | Delta of `pswpout` | counter | 60 s | yes | none |
| `server.memory.page_faults` | Minor plus major page faults per second | faults/second | Delta of `pgfault` | counter | 60 s | yes | none |
| `server.memory.major_page_faults` | Major page faults per second | faults/second | Delta of `pgmajfault` | counter | 60 s | yes | none |

Memory caveats:

- `MemAvailable` is the preferred basis for application memory pressure. It is not the same as `MemFree`.
- Cache and buffer memory are not a leak merely because they are large. Show cache separately from `used_bytes`.
- Values in `/proc/meminfo` are normally kibibytes and must be multiplied by 1024. Confirm the header unit once per probe version.
- Page counters use the kernel page size, not a hard-coded 4096.


### 6.4 System information

| Metric key or inventory field | Description | Unit | Source and method | Kind | Default interval | History | Privilege |
|---|---|---|---|---|---:|---|---|
| `server.hostname` | Current hostname | text | `/proc/sys/kernel/hostname` and reverse lookup only if configured | inventory | inventory | no | none |
| `server.os_name` / `server.os_version` | Distribution identity | text | `/etc/os-release` (`ID`, `VERSION_ID`, `PRETTY_NAME`) | inventory | inventory | no | none |
| `server.kernel_version` | Running kernel | text | `/proc/sys/kernel/osrelease` or `uname` | inventory | inventory | no | none |
| `server.architecture` | CPU architecture | text | `os.uname().machine` | inventory | inventory | no | none |
| `server.timezone` | Configured timezone | text | `/etc/timezone` or `/etc/localtime` link target | inventory | inventory | no | none |
| `server.system.uptime_seconds` | Seconds since boot | seconds | First field of `/proc/uptime` | gauge | 30 s | yes | none |
| `server.boot_time` | Boot instant estimated from wall clock minus uptime | timestamp | Source wall time minus uptime; cross-check `/proc/stat` `btime` | inventory | inventory | no | none |
| `server.system.cpu_cores` | Online CPU count | cores | Count of `cpuN` in `/proc/stat` | gauge | inventory | no | none |
| `server.system.memory_total_bytes` | Total physical memory | bytes | `MemTotal` | gauge | inventory | no | none |
| `server.system.clock_skew_seconds` | Difference between remote wall clock and central receipt time, corrected for known one-way latency when available | seconds | Probe wall time versus collector receipt time | gauge | every probe | yes | none |
| `server.system.probe_duration_ms` | Wall time used by the remote probe | milliseconds | Probe start/end monotonic timestamps | gauge | every probe | yes | none |
| `server.system.ntp_synchronized` | Whether time synchronization is reported as active | boolean | Optional `timedatectl` or `chronyc` output; null if unavailable | gauge | inventory | yes | none |

System caveats:

- Hostname is display metadata. Never use it as the primary key.
- Clock skew is informational. Do not adjust stored sample timestamps to hide it. Rates use monotonic time within a boot.
- `btime` is seconds since the Unix epoch and can be used to cross-check uptime.

### 6.5 Filesystem and capacity metrics

| Metric key | Description | Unit | Source and method | Kind | Default interval | History | Privilege |
|---|---|---|---|---|---:|---|---|
| `server.filesystem.total_bytes` | Filesystem capacity | bytes | `statvfs` `f_frsize * f_blocks` | gauge | 300 s | yes | read/traverse to mount point |
| `server.filesystem.free_bytes` | Free blocks | bytes | `f_frsize * f_bfree` | gauge | 300 s | yes | read/traverse to mount point |
| `server.filesystem.available_bytes` | Space available to unprivileged users | bytes | `f_frsize * f_bavail` | gauge | 300 s | yes | read/traverse to mount point |
| `server.filesystem.reserved_bytes` | Root-reserved or otherwise unavailable space | bytes | `free_bytes - available_bytes` | gauge | 300 s | yes | read/traverse to mount point |
| `server.filesystem.used_bytes` | Used blocks | bytes | `total_bytes - free_bytes` | gauge | 300 s | yes | read/traverse to mount point |
| `server.filesystem.used_pct` | Capacity used as reported by df-style accounting | percent | `100 * used / (used + available)` when the denominator is positive | gauge | 300 s | yes | read/traverse to mount point |
| `server.filesystem.inode_total` | Total inodes | count | `f_files` | gauge | 300 s | yes | read/traverse to mount point |
| `server.filesystem.inode_free` | Free inodes | count | `f_ffree` | gauge | 300 s | yes | read/traverse to mount point |
| `server.filesystem.inode_available` | Inodes available to unprivileged users | count | `f_favail` | gauge | 300 s | yes | read/traverse to mount point |
| `server.filesystem.inode_used` | Used inodes | count | `inode_total - inode_free` | gauge | 300 s | yes | read/traverse to mount point |
| `server.filesystem.inode_used_pct` | Inode utilization | percent | `100 * inode_used / (inode_used + inode_available)` when positive | gauge | 300 s | yes | read/traverse to mount point |
| `server.filesystem.read_only` | Mount is read-only | boolean | `f_flag` read-only flag or mountinfo options | gauge | 300 s | yes | none |
| `server.filesystem.present` | Mount is currently present | boolean | Current mountinfo scan | gauge | 300 s | yes | none |

All filesystem metrics are dimensioned by `filesystem_id`. The inventory stores mount point, device, filesystem type, mount options, and flags once.

Filesystem collection rules:

- Read `/proc/self/mountinfo` for mount IDs, parent IDs, device major/minor, root, mount point, options, and filesystem type. Unescape octal path sequences such as `\\040` before display.
- Use `statvfs` for values. `df` is an optional diagnostic and must not be the only source.
- Use a per-mount timeout. A hung network filesystem must not hang the whole probe. Mark the mount `timeout` or `unavailable`.
- Do not silently include pseudo filesystems in capacity totals. Store them with `is_pseudo` or exclude them from fleet totals.
- NFS, CIFS, FUSE, and other network filesystems are collected only when enabled. They are marked `is_network` and excluded from local-capacity summaries.
- Bind mounts share a device. Show each mount point when useful, but deduplicate capacity totals by the underlying filesystem instance.


### 6.6 Storage topology and accounting rules

Storage is a layered graph, not a flat list. Store each layer explicitly:

| Layer | Examples | Capacity meaning | Must not be added to |
|---|---|---|---|
| Physical whole disk | `/dev/sda`, NVMe namespace | Raw device capacity | partitions, filesystems, ASM groups |
| Partition | `/dev/sda1` | Partition capacity | parent disk capacity |
| Software RAID | md device | RAID array capacity | member disks |
| LVM PV / VG / LV | `/dev/mapper/vg-lv` | VG free space or LV size | physical PV capacity plus LV capacity |
| Multipath device | `/dev/mapper/mpatha` | Presented LUN capacity | underlying paths and whole disks |
| Filesystem | ext4, xfs, nfs | Mounted filesystem capacity | the backing device capacity |
| ASM disk | ASM member device | ASM raw member capacity | the same underlying block device |
| ASM disk group | `+DATA`, `+FRA` | ASM logical group capacity | filesystem or raw-device capacity |

Accounting rules:

- Each inventory row has a `layer` and a parent link. The UI offers views by layer or by selected entity. It never sums across layers by default.
- Filesystem utilization is shown at the mount-point level. Whole-disk capacity is shown separately as raw capacity.
- LVM volume size is not additional capacity beyond the volume group. Show VG free space separately if `lvs`/`vgs` is enabled.
- Multipath paths and their underlying disks represent the same storage. Do not count both as independent capacity.
- ASM disk-group capacity is a logical layer. It must not be added to the filesystem capacity used by the same physical LUNs.
- Oracle datafile allocated bytes are not the same as filesystem used bytes. A datafile can be sparse, autoextend, or stored in ASM. Show Oracle allocation separately and map it to a filesystem or disk group when possible.
- Unmapped storage is an explicit state, not an empty success.

Topology sources:

| Source | Mandatory | Use |
|---|---|---|
| `/sys/block`, `/sys/class/block` | yes | Device names, major/minor, size, queue attributes, slaves, device-mapper names |
| `lsblk -J` | recommended | Cross-checked topology for whole disks, partitions, LVM, multipath, mount points; sysfs fallback when unavailable |
| `/proc/self/mountinfo` | yes | Mount identity and device major/minor |
| `pvs`, `vgs`, `lvs` | optional | Precise LVM names and free extents, behind a read-only wrapper |
| `multipath -ll` or `multipathd show maps` | optional | Multipath path and health detail, behind a wrapper |
| `smartctl` / `nvme` | optional | Device health, behind a wrapper |

If `lsblk` columns differ by util-linux version, the probe uses a minimum stable column set and reads sysfs for the rest. Unknown optional tools do not fail the storage group.


### 6.7 Disk I/O metrics

| Metric key | Description | Unit | Source and method | Kind | Default interval | History | Privilege |
|---|---|---|---|---|---:|---|---|
| `server.disk.read_bytes` | Bytes read per second | bytes/second | Delta of `sectors_read * 512` from `/proc/diskstats` | counter | 60 s | yes | none |
| `server.disk.write_bytes` | Bytes written per second | bytes/second | Delta of `sectors_written * 512` | counter | 60 s | yes | none |
| `server.disk.read_ops` | Read completions per second | ops/second | Delta of `reads_completed` | counter | 60 s | yes | none |
| `server.disk.write_ops` | Write completions per second | ops/second | Delta of `writes_completed` | counter | 60 s | yes | none |
| `server.disk.read_iops` | Read IOPS | ops/second | Derived from read completions and monotonic interval | gauge | 60 s | yes | none |
| `server.disk.write_iops` | Write IOPS | ops/second | Derived from write completions and monotonic interval | gauge | 60 s | yes | none |
| `server.disk.read_latency_ms` | Average read time per completion | milliseconds | Delta of `time_reading` divided by read completions | gauge | 60 s | yes | none |
| `server.disk.write_latency_ms` | Average write time per completion | milliseconds | Delta of `time_writing` divided by write completions | gauge | 60 s | yes | none |
| `server.disk.await_ms` | Average time per request | milliseconds | Delta of read plus write time divided by read plus write completions | gauge | 60 s | yes | none |
| `server.disk.queue_depth` | Average weighted in-flight requests | requests | Delta of `weighted_time_io` divided by elapsed milliseconds | gauge | 60 s | yes | none |
| `server.disk.utilization_pct` | Percent of elapsed time with I/O in progress | percent | `100 * delta_time_io / delta_elapsed_ms` | gauge | 60 s | yes | none |
| `server.disk.ios_in_progress` | Current in-flight I/O | requests | `diskstats` field 12 | gauge | 60 s | yes | none |
| `server.disk.discards` | Discard completions per second | ops/second | Optional newer `diskstats` fields | counter | 60 s | yes | none |
| `server.disk.flushes` | Flush completions per second | ops/second | Optional newer `diskstats` fields | counter | 60 s | yes | none |

`/proc/diskstats` rules:

- The sector unit in this interface is 512 bytes, regardless of the device logical sector size. Do not substitute the physical sector size.
- Parse at least the standard 14 fields. Discard and flush fields are optional and must not break older kernels.
- Exclude loop, ram, and zram devices from default capacity and I/O views. Keep them available as hidden inventory rows if discovered.
- Exclude partitions from whole-disk I/O summaries to avoid double counting. Partitions are present for topology and drill-down.
- Do not sum LVM, multipath, and their backing devices into one total. Show each layer or present a selected layer.
- A counter reset or boot change invalidates rates until a new baseline exists.

### 6.8 Disk and SMART health metrics

| Metric key | Description | Unit | Source and method | Kind | Default interval | History | Privilege |
|---|---|---|---|---|---:|---|---|
| `server.disk.smart_health_passed` | Device health assessment | boolean | SMART/NVMe health result; null if unsupported | gauge | 3600 s | yes | root or narrow helper |
| `server.disk.smart_exit_status` | Raw smartctl exit bitmask | bitmask | smartctl exit code; not shown as a health conclusion alone | gauge | 3600 s | yes | root or narrow helper |
| `server.disk.temperature_c` | Device temperature | Celsius | SMART/NVMe attribute when reported | gauge | 3600 s | yes | root or narrow helper |
| `server.disk.reallocated_sectors` | Reallocated-sector count | sectors | SMART attribute when reported | gauge | 3600 s | yes | root or narrow helper |
| `server.disk.pending_sectors` | Pending-sector count | sectors | SMART attribute when reported | gauge | 3600 s | yes | root or narrow helper |
| `server.disk.uncorrectable_sectors` | Offline uncorrectable count | sectors | SMART attribute when reported | gauge | 3600 s | yes | root or narrow helper |
| `server.disk.power_on_hours` | Device power-on hours | hours | SMART attribute when reported | gauge | 3600 s | yes | root or narrow helper |
| `server.disk.media_errors` | NVMe media errors | count | NVMe smart-log when available | gauge | 3600 s | yes | root or narrow helper |

SMART rules:

- SMART is optional. Virtual disks, cloud volumes, and some RAID controllers do not expose it. Missing SMART is `unsupported`, not a failed disk.
- `smartctl` exit status is a bitmask. Store the raw value and expose a health field only when the device reports a health assessment.
- Never allow the probe to pass arbitrary smartctl options or arbitrary device paths. The privileged wrapper accepts only a fixed device allowlist and fixed read-only flags.
- Prefer JSON output from smartmontools 7.x. Fall back to a bounded text parser when necessary; record parse failure rather than guessing.
- Hardware RAID controller health is out of scope unless a vendor tool is separately approved.


### 6.9 Network metrics

| Metric key | Description | Unit | Source and method | Kind | Default interval | History | Privilege |
|---|---|---|---|---|---:|---|---|
| `server.network.rx_bytes` | Received bytes per second | bytes/second | Delta of `/proc/net/dev` receive bytes | counter | 30 s | yes | none |
| `server.network.tx_bytes` | Transmitted bytes per second | bytes/second | Delta of transmit bytes | counter | 30 s | yes | none |
| `server.network.rx_packets` | Received packets per second | packets/second | Delta of receive packets | counter | 30 s | yes | none |
| `server.network.tx_packets` | Transmitted packets per second | packets/second | Delta of transmit packets | counter | 30 s | yes | none |
| `server.network.rx_errors` | Receive errors per second | errors/second | Delta of receive errors | counter | 30 s | yes | none |
| `server.network.tx_errors` | Transmit errors per second | errors/second | Delta of transmit errors | counter | 30 s | yes | none |
| `server.network.rx_dropped` | Receive drops per second | drops/second | Delta of receive drops | counter | 30 s | yes | none |
| `server.network.tx_dropped` | Transmit drops per second | drops/second | Delta of transmit drops | counter | 30 s | yes | none |
| `server.network.rx_bandwidth_pct` | Receive utilization of link speed | percent | `100 * delta bytes * 8 / (delta seconds * speed_mbps * 1000000)` when speed is known | gauge | 30 s | yes | none |
| `server.network.tx_bandwidth_pct` | Transmit utilization of link speed | percent | Same calculation with transmit bytes | gauge | 30 s | yes | none |
| `server.network.link_up` | Interface operational state | boolean | `/sys/class/net/IFACE/operstate` | gauge | 30 s | yes | none |
| `server.network.speed_mbps` | Reported link speed | Mbps | `/sys/class/net/IFACE/speed`; null for unknown or virtual | gauge | 30 s | yes | none |

Network rules:

- Dimension by `interface_id`. Exclude loopback from default utilization totals but keep it visible as a hidden inventory row.
- Interface addresses, MAC, MTU, driver, and virtual/physical classification are current inventory. Do not repeat them in every sample.
- If link speed is unknown, bandwidth utilization remains null. Do not infer a speed from observed traffic.
- A counter reset invalidates rates until a new baseline.
- `ethtool` advanced statistics are optional and not required for the core catalog.

### 6.10 Oracle storage-path metrics

These metrics come from fixed database queries, not from the OS probe. They answer where Oracle stores data and how much Oracle has allocated. They do not replace filesystem or ASM capacity accounting.

| Metric key | Description | Unit | Source and method | Kind | Default interval | History | Privilege |
|---|---|---|---|---|---:|---|---|
| `oracle.storage.datafile_allocated_bytes` | Sum of datafile allocated bytes | bytes | `V$DATAFILE.BYTES`, grouped by path or tablespace | gauge | 300 s | yes | SELECT on V$DATAFILE |
| `oracle.storage.datafile_max_bytes` | Sum of datafile maximum bytes | bytes | `V$DATAFILE.MAXBYTES` where finite | gauge | 300 s | yes | SELECT on V$DATAFILE |
| `oracle.storage.tempfile_allocated_bytes` | Sum of tempfile allocated bytes | bytes | `V$TEMPFILE.BYTES` | gauge | 300 s | yes | SELECT on V$TEMPFILE |
| `oracle.storage.redo_member_bytes` | Total redo member bytes | bytes | `V$LOGFILE` joined to `V$LOG` sizes | gauge | 300 s | yes | SELECT on V$LOGFILE, V$LOG |
| `oracle.storage.fra_space_limit_bytes` | FRA configured limit | bytes | `V$RECOVERY_FILE_DEST.SPACE_LIMIT` | gauge | 300 s | yes | SELECT on V$RECOVERY_FILE_DEST |
| `oracle.storage.fra_space_used_bytes` | FRA used space | bytes | `SPACE_USED` | gauge | 300 s | yes | SELECT on V$RECOVERY_FILE_DEST |
| `oracle.storage.fra_space_reclaimable_bytes` | FRA reclaimable space | bytes | `SPACE_RECLAIMABLE` | gauge | 300 s | yes | SELECT on V$RECOVERY_FILE_DEST |
| `oracle.storage.fra_used_pct` | FRA utilization | percent | `100 * used / limit` when limit is positive | gauge | 300 s | yes | SELECT on V$RECOVERY_FILE_DEST |
| `oracle.storage.unmapped_path_count` | Oracle storage paths not mapped to a known filesystem or disk group | count | Normalized path inventory join | gauge | 300 s | yes | same as path discovery |


Representative fixed queries:

```sql
SELECT name, bytes, block_size, maxbytes, autoextensible, status, file#, ts#
FROM   v$datafile
ORDER  BY file#
FETCH FIRST :row_limit ROWS ONLY;

SELECT name, bytes, block_size, maxbytes, autoextensible, status, file#, ts#
FROM   v$tempfile
ORDER  BY file#
FETCH FIRST :row_limit ROWS ONLY;

SELECT lf.group#, lf.member, lg.bytes
FROM   v$logfile lf
JOIN   v$log lg ON lg.group# = lf.group#
ORDER  BY lf.group#, lf.member
FETCH FIRST :row_limit ROWS ONLY;

SELECT name, space_limit, space_used, space_reclaimable, number_of_files
FROM   v$recovery_file_dest;

SELECT name, value
FROM   v$parameter
WHERE  name IN ('db_create_file_dest', 'db_recovery_file_dest', 'audit_file_dest', 'diagnostic_dest');

SELECT name, value
FROM   v$diag_info
ORDER  BY name
FETCH FIRST :row_limit ROWS ONLY;
```

Path mapping:

1. A path beginning with `+` is an ASM file name. Extract the disk-group name and map it to `op_asm_diskgroups`. Do not attempt to `statvfs` it.
2. A normal filesystem path maps to the longest matching mount point in the current filesystem inventory. Resolve symlinks only when the account can traverse them; otherwise keep the raw path and mark mapping confidence.
3. Paths under an inaccessible Oracle Home or data directory can still be listed from Oracle. Capacity comes from the mapped filesystem, not from the path itself.
4. FRA can be a filesystem path or an ASM disk group. Use `V$RECOVERY_FILE_DEST.NAME` and the same mapping rules.
5. Oracle software and diagnostic locations are not reliably discoverable from the database alone. Use `V$DIAG_INFO`, `V$PARAMETER` where available, and optional Admin-entered hints.
6. Store path text only in inventory, bounded and escaped. Do not return file contents, SQL text, credentials, or bind values.

Required target grants for this optional capability are separate from the current collector grants: `V$DATAFILE`, `V$TEMPFILE`, `V$LOGFILE`, `V$LOG`, `V$RECOVERY_FILE_DEST`, `V$PARAMETER`, and `V$DIAG_INFO` (or their underlying `V_$` objects). A missing grant becomes `insufficient_privileges`; it never broadens access automatically.


## 7. ASM monitoring design

### 7.1 Goals and scope

ASM monitoring is independent from filesystem monitoring. It reports the logical storage pool used by Oracle, not the Linux mount points that may back it. The first design covers:

- Disk-group state, redundancy type, raw capacity, free capacity, used capacity, usable file headroom, required mirror reserve, offline disks, and compatibility attributes.
- Member disks, paths, failure groups, mount/header/mode state, capacity, and read/write counters where available.
- Rebalance and other long-running operations with power, state, estimated work, completed work, and estimated time.
- Database clients using each disk group.
- Disk-group attributes.

ASM is optional. A server or database without ASM is a normal supported state.

### 7.2 Capacity semantics

The following values are not interchangeable:

| Value | Oracle meaning | OraPulse use |
|---|---|---|
| `TOTAL_MB` | Total raw capacity reported across the disk group | Raw capacity denominator; convert to bytes for charts |
| `FREE_MB` | Unused raw capacity in the disk group | Raw free headroom; used = total - free |
| `USABLE_FILE_MB` | Free space that can safely be used for new files while preserving the configured redundancy | Capacity-planning headroom; store separately and never replace it with `FREE_MB` |
| `REQUIRED_MIRROR_FREE_MB` | Free space required to restore redundancy after a failure-group loss | Safety reserve; show separately |
| `OFFLINE_DISKS` | Count of offline member disks | Health signal; nonzero requires investigation |

Rules:

- `asm.diskgroup.used_bytes = total_bytes - free_bytes`. Label it raw used capacity.
- `asm.diskgroup.used_pct = 100 * used_bytes / total_bytes` when total is positive. This is raw utilization, not usable-file utilization.
- `USABLE_FILE_MB` can be negative when the group cannot tolerate another failure or cannot satisfy redundancy. Store the signed value; do not clamp it to zero.
- Do not derive `USABLE_FILE_MB` by subtracting `REQUIRED_MIRROR_FREE_MB` from `FREE_MB`. Oracle already computes usable file space, and the relationship depends on redundancy and allocation.
- Do not present `FREE_MB` and `USABLE_FILE_MB` as the same gauge or sum them.
- Display raw capacity, usable headroom, and required mirror reserve as separate numbers with distinct labels.

### 7.3 Source views and frequency

| View | Purpose | Preferred frequency | Notes |
|---|---|---:|---|
| `V$ASM_DISKGROUP_STAT` | Routine disk-group capacity/state | 300 s | Lightweight; use for frequent capacity sampling. |
| `V$ASM_DISKGROUP` | Full disk-group inventory and compatibility | 3600 s | Performs discovery and can be expensive. Do not poll frequently. |
| `V$ASM_DISK_STAT` | Routine disk capacity and I/O counters | 300 s | Use for member-disk statistics. |
| `V$ASM_DISK` | Full disk inventory, path, failure group, header/mode state | 3600 s | Discovery is expensive. Do not poll frequently. |
| `V$ASM_OPERATION` | Current rebalance/other operation | 60 s while active; 300 s otherwise | Low row count. |
| `V$ASM_CLIENT` | Databases using disk groups | 300 s | Mapping and status; low row count. |
| `V$ASM_ATTRIBUTE` | Disk-group attributes | 3600 s | Current configuration, not time series. |
| `V$ASM_DISK_IOSTAT` | Optional disk I/O detail | 300 s if available | Use only when the target exposes the view and columns; do not require it. |
| `GV$ASM_*` equivalents | RAC / multi-instance | deferred | Requires INST_ID dimensions, cluster identity, and duplicate suppression. |

`V$ASM_DISKGROUP` and `V$ASM_DISK` are discovery views. The implementation must use the `_STAT` variants for routine polling and reserve the full views for inventory refresh.


### 7.4 Connection modes

**Mode A -- database-instance views (preferred)**

Extend the existing database monitoring user with only the required `V_$ASM_*` grants. Query the ASM views from the database instance. This is preferred because the account and network path already exist.

Limitations to verify on each target:

- Row visibility depends on whether the session is attached to an ASM instance or a database instance. Some database instances expose only the disk groups used by that database, and some releases expose no rows for groups that are not open to the database.
- `V$ASM_OPERATION` and `V$ASM_CLIENT` may be unavailable or limited from a database instance. The collector records `view_unavailable` or `unsupported` and leaves the ASM section explicitly incomplete.
- If the database uses no ASM, the group is `asm_not_configured`; an empty successful result is acceptable only when the database is known not to use ASM.

**Mode B -- direct ASM instance (optional fallback)**

Register a separate ASM target with host, port, service name, and an explicitly approved authentication mode. This mode is required only when the database instance cannot expose the needed rows.

Direct ASM access is privileged. Many ASM releases do not support ordinary database users or fine-grained `CREATE USER` grants in the ASM instance. Access is normally `SYSASM` or `SYSDBA`. This is a security exception, not the default.

If implemented, it must:

- Add an explicit `sysasm` authentication mode with a production policy as strict as the current SYSDBA policy.
- Require an explicit setting such as `ORAPULSE_ALLOW_ASM_PRIVILEGED` and an environment review.
- Use the same encrypted-secret storage, fixed SQL, read-only transaction, row limits, and call timeouts.
- Never use OS authentication, `asmcmd`, a shell, or an Oracle Home dependency.
- Keep the ASM credential separate from every database credential.

**Same server, different Oracle Homes**

No Oracle Home is needed in thin-driver mode. The ASM and database listeners are reached over TCP by service name. The design does not run `sqlplus`, `asmcmd`, or a local Oracle client.

**RAC**

RAC is not part of the first implementation. A later phase must use `GV$ASM_*`, add `INST_ID`, identify the cluster, and deduplicate cluster-wide disk groups. Do not count the same disk group once per RAC node in fleet totals.


### 7.5 Representative fixed queries

All statements are fixed, bind only the row limit, run in a read-only transaction, and fetch a bounded number of rows.

```sql
SELECT group_number, name, state, type, total_mb, free_mb,
       usable_file_mb, required_mirror_free_mb, offline_disks
FROM   v$asm_diskgroup_stat
ORDER  BY name
FETCH FIRST :row_limit ROWS ONLY;

SELECT group_number, name, state, type, total_mb, free_mb,
       usable_file_mb, required_mirror_free_mb, offline_disks,
       compatibility, database_compatibility, sector_size,
       logical_sector_size, block_size, allocation_unit_size, voting_files
FROM   v$asm_diskgroup
ORDER  BY name
FETCH FIRST :row_limit ROWS ONLY;

SELECT group_number, disk_number, name, total_mb, free_mb,
       reads, writes, read_errs, write_errs, read_timeout, write_timeout,
       bytes_read, bytes_written
FROM   v$asm_disk_stat
ORDER  BY group_number, disk_number
FETCH FIRST :row_limit ROWS ONLY;

SELECT group_number, disk_number, name, path, failgroup, mount_status,
       header_status, mode_status, state, total_mb, free_mb, os_mb,
       sector_size, logical_sector_size, voting_file
FROM   v$asm_disk
ORDER  BY group_number, disk_number
FETCH FIRST :row_limit ROWS ONLY;

SELECT group_number, operation, state, power, actual, sofar,
       est_work, est_rate, est_minutes, error
FROM   v$asm_operation
ORDER  BY group_number
FETCH FIRST :row_limit ROWS ONLY;

SELECT group_number, instance_name, db_name, status, software_version,
       compatible_version, cluster_name
FROM   v$asm_client
ORDER  BY group_number, db_name, instance_name
FETCH FIRST :row_limit ROWS ONLY;

SELECT group_number, name, value, type, read_only
FROM   v$asm_attribute
ORDER  BY group_number, name
FETCH FIRST :row_limit ROWS ONLY;
```

The exact column set for `V$ASM_OPERATION`, `V$ASM_CLIENT`, `V$ASM_ATTRIBUTE`, and `V$ASM_DISK_IOSTAT` varies by Oracle release and must be validated on each target before enabling those capabilities. A missing column is `view_unavailable` or `unsupported`; the collector does not probe speculative alternatives. The local repository reference documents `V$ASM_DISK` and `V$ASM_DISKGROUP` columns in detail but not the full column list for the other ASM views, so those are explicitly unverified here.


### 7.6 ASM metric catalog

| Metric key | Description | Unit | Source | Kind | Default interval | History | Privilege |
|---|---|---|---|---|---:|---|---|
| `asm.diskgroup.total_bytes` | Raw disk-group capacity | bytes | `V$ASM_DISKGROUP_STAT.TOTAL_MB * 1048576` | gauge | 300 s | yes | ASM view SELECT |
| `asm.diskgroup.free_bytes` | Raw free capacity | bytes | `FREE_MB * 1048576` | gauge | 300 s | yes | ASM view SELECT |
| `asm.diskgroup.used_bytes` | Raw used capacity | bytes | `total_bytes - free_bytes` | gauge | 300 s | yes | ASM view SELECT |
| `asm.diskgroup.used_pct` | Raw capacity utilization | percent | `100 * used_bytes / total_bytes` | gauge | 300 s | yes | ASM view SELECT |
| `asm.diskgroup.usable_file_bytes` | Safely usable file headroom | bytes | `USABLE_FILE_MB * 1048576`; may be negative | gauge | 300 s | yes | ASM view SELECT |
| `asm.diskgroup.required_mirror_free_bytes` | Reserve needed to restore redundancy | bytes | `REQUIRED_MIRROR_FREE_MB * 1048576` | gauge | 300 s | yes | ASM view SELECT |
| `asm.diskgroup.offline_disks` | Offline member-disk count | count | `OFFLINE_DISKS` | gauge | 300 s | yes | ASM view SELECT |
| `asm.diskgroup.mounted` | Group is mounted for use | boolean | `STATE = MOUNTED` normalization | gauge | 300 s | yes | ASM view SELECT |
| `asm.diskgroup.healthy` | Group state and offline count indicate normal service | boolean | Derived from state and offline disks | gauge | 300 s | yes | ASM view SELECT |
| `asm.disk.total_bytes` | Member-disk total capacity | bytes | `TOTAL_MB * 1048576` | gauge | 300 s | yes | ASM view SELECT |
| `asm.disk.free_bytes` | Member-disk free capacity | bytes | `FREE_MB * 1048576` | gauge | 300 s | yes | ASM view SELECT |
| `asm.disk.read_ops` | Disk read requests per second | ops/second | Delta of `READS` | counter | 300 s | yes | ASM view SELECT |
| `asm.disk.write_ops` | Disk write requests per second | ops/second | Delta of `WRITES` | counter | 300 s | yes | ASM view SELECT |
| `asm.disk.read_bytes` | Disk bytes read per second | bytes/second | Delta of `BYTES_READ` | counter | 300 s | yes | ASM view SELECT |
| `asm.disk.write_bytes` | Disk bytes written per second | bytes/second | Delta of `BYTES_WRITTEN` | counter | 300 s | yes | ASM view SELECT |
| `asm.disk.read_errors` | Read errors per second | errors/second | Delta of `READ_ERRS` | counter | 300 s | yes | ASM view SELECT |
| `asm.disk.write_errors` | Write errors per second | errors/second | Delta of `WRITE_ERRS` | counter | 300 s | yes | ASM view SELECT |
| `asm.disk.read_timeouts` | Read timeouts per second | timeouts/second | Delta of `READ_TIMEOUT` | counter | 300 s | yes | ASM view SELECT |
| `asm.disk.write_timeouts` | Write timeouts per second | timeouts/second | Delta of `WRITE_TIMEOUT` | counter | 300 s | yes | ASM view SELECT |
| `asm.operation.active` | A long-running operation is present | boolean | Row exists in `V$ASM_OPERATION` | gauge | 60 s | yes | ASM view SELECT |
| `asm.operation.power` | Requested rebalance power | power | `POWER` | gauge | 60 s | yes | ASM view SELECT |
| `asm.operation.actual` | Actual power in use | power | `ACTUAL` | gauge | 60 s | yes | ASM view SELECT |
| `asm.operation.sofar` | Work completed | work units | `SOFAR` | gauge | 60 s | yes | ASM view SELECT |
| `asm.operation.est_work` | Estimated total work | work units | `EST_WORK` | gauge | 60 s | yes | ASM view SELECT |
| `asm.operation.est_rate` | Estimated work rate | work units/minute | `EST_RATE` | gauge | 60 s | yes | ASM view SELECT |
| `asm.operation.est_minutes` | Estimated minutes remaining | minutes | `EST_MINUTES` | gauge | 60 s | yes | ASM view SELECT |
| `asm.operation.progress_pct` | Completed work percentage | percent | `100 * sofar / est_work` when estimate is positive | gauge | 60 s | yes | ASM view SELECT |
| `asm.client.count` | Database clients using a disk group | count | Count of `V$ASM_CLIENT` rows per group | gauge | 300 s | yes | ASM view SELECT |

Operation state text, disk paths, failure groups, compatibility strings, and attributes are current inventory. Scalar progress and capacity are historical samples.

### 7.7 ASM behavior and failure rules

- A missing ASM view or missing grant is recorded per capability. It does not make the server unreachable and does not discard OS metrics.
- A non-ASM database is not an error. Mark ASM as not configured or unsupported.
- If `V$ASM_DISKGROUP_STAT` is available but `V$ASM_DISK` is not, disk-group capacity can still be shown while disk detail is unavailable.
- If `USABLE_FILE_MB` is absent, leave it null. Do not substitute `FREE_MB`.
- If `OFFLINE_DISKS` is nonzero, the group is degraded even when `STATE` remains mounted.
- If `USABLE_FILE_MB` is negative, show the negative value and an explicit risk state. Do not clamp or hide it.
- A rebalance operation is not a failure by itself. Show active operation progress and the requested/actual power.
- ASM disk names, paths, and failure groups are infrastructure-sensitive. Restrict them to Admin by default.


## 8. OS user and privilege requirements

The probe must run as a dedicated, non-interactive operating-system account. It must not run as `root`, as the Oracle software owner, or as a shared automation account. Every read is optional: a denied or unavailable source becomes a capability state, never a zero value.

The access statements below combine procfs, sysfs, and utility semantics with the current OraPulse security rules. Exact mount options, ACLs, SELinux or AppArmor policy, kernel version, and distribution packaging vary. The server connection test must verify each capability on the actual host before collection is enabled. Statements marked assumed require that verification.

### 8.1 Account model options

| Option | Privilege profile | Security assessment | Operational cost | Coverage | Verdict |
|---|---|---|---|---|---|
| Dedicated unprivileged account | Login by key only, forced command, no sudo | Smallest blast radius. Cannot read raw block devices or privileged LVM and multipath state. | One account and key per server. | CPU, memory, load, uptime, network, filesystem capacity and inodes, disk I/O counters, sysfs topology. | Required baseline. |
| Dedicated unprivileged account plus narrow root helpers | Baseline plus three root-owned helper subcommands for SMART, LVM, and multipath | Root exists only inside fixed helpers with no caller-supplied paths or shell. Reviewable and auditable. | Helper installation, sudoers review, SELinux policy. | Adds SMART health, LVM and multipath current inventory. | Recommended production profile. |
| Shared Oracle owner account | Login as `oracle` | Far too broad: Oracle Home, wallets, trace files, environment files, and often ASM devices. Violates least privilege and mixes identities. | Low. | Almost everything. | Rejected. |
| Generic automation account with passwordless `sudo ALL` | Broad root | Any compromise of the collector or key becomes full root on every server. | Low. | Everything. | Rejected. |
| Agent service account with systemd and selected capabilities | Long-running local service, root or `CAP_*` | Appropriate only if the push-agent option is selected. It adds a listening or privileged local endpoint. | Agent packaging, upgrade, heartbeat, and certificate lifecycle. | Everything the agent implements. | Deferred option, not the SSH baseline. |

The recommended production profile is the second row: a dedicated unprivileged account for all baseline metrics, plus fixed root-owned helpers for the three optional privileged reads. The helpers are part of the probe package, not a general sudo grant.

### 8.2 Exact recommended account configuration

Use the same account name on every host so the probe contract and documentation stay simple. The account must be a system account with no usable password. The login shell can be `/bin/bash` because `sshd` executes the forced command through the account shell; a shell of `/usr/sbin/nologin` would prevent the forced command from running. The forced command and the absence of a terminal are the primary controls.

| Property | Recommended value | Reason |
|---|---|---|
| Account name | `orapulse` | Fixed identity; no dependency on the Oracle owner name. |
| Account type | System account in the distribution system UID range | No interactive human use. |
| Primary group | `orapulse` | No shared group privileges. |
| Supplementary groups | None by default | The `disk` group grants raw block-device reads and is not required. Oracle groups are not required for the SQL path. |
| Home directory | `/var/lib/orapulse`, mode `0700`, owned by `orapulse` | Holds only the restricted SSH directory and probe state, if any. |
| Login shell | `/bin/bash`, password locked | Required for `sshd` forced-command execution. No password login. |
| SSH directory | `/var/lib/orapulse/.ssh`, mode `0700`; `authorized_keys` mode `0600` | OpenSSH permission requirements. |
| SSH key type | Ed25519, one generated keypair per server | Limits blast radius and enables independent retirement. |
| Host key policy | Pinned fingerprint per server, `StrictHostKeyChecking=yes` | Prevents silent host substitution. |
| Probe binary | `/usr/local/lib/orapulse/bin/orapulse-probe`, root-owned, mode `0755` | The account can execute but cannot modify it. |
| Helper binary | `/usr/local/lib/orapulse/bin/orapulse-helper`, root-owned, mode `0755` | Root-owned fixed code for optional privileged reads. |
| Sudo policy | `NOPASSWD` for exact helper subcommands only, `!requiretty`, no environment inheritance | Non-interactive collection without broad root. |

The account must not be added to `wheel`, `sudo`, `adm`, `disk`, `oracle`, `oinstall`, `dba`, `asmdba`, `asmoper`, or `asmadmin`. Any exception requires a written review. In particular, membership in `disk` or `oracle` is not a substitute for the fixed helpers and exposes far more than the three optional reads.


### 8.3 SSH and forced-command controls

The `authorized_keys` entry is the primary authorization boundary. It must bind the key to one source address, one forced command, and no interactive facilities. A representative entry is:

```text
restrict,from="203.0.113.10",command="/usr/local/lib/orapulse/bin/orapulse-probe" ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIPLACEHOLDER orapulse-collector
```

`restrict` disables PTY allocation, agent forwarding, port forwarding, X11 forwarding, and user rc files. It is available in OpenSSH 7.2 and later. On older releases, use the explicit equivalent: `no-pty,no-agent-forwarding,no-port-forwarding,no-X11-forwarding,no-user-rc`. The key must be Ed25519 or another modern algorithm; RSA with SHA-1 must not be accepted.

The forced command ignores any client shell. If the collector needs to choose a profile, `sshd` exposes the client request in `SSH_ORIGINAL_COMMAND`. The wrapper must accept only an exact, predeclared set such as `--profile fast`, `--profile io`, `--profile storage`, `--profile inventory`, or `--profile health`. It must reject every other byte, including shell metacharacters, whitespace variants, extra arguments, and empty input. It must never call `eval`, `sh -c`, or a shell with the raw string. The strongest variant is one key per profile, with the profile embedded in the forced command so the client cannot choose at all.

The probe must start with a sanitized environment, absolute binary paths, `umask 077`, no `BASH_ENV`, no user profile, and a fixed `PATH`. It must not read files based on caller-supplied paths. Its stdout is the JSON contract; diagnostics go to stderr and are discarded or summarized as a safe category.

The collector must use these SSH client controls:

| Control | Required value | Purpose |
|---|---|---|
| Authentication | `BatchMode=yes`, `PubkeyAuthentication=yes`, `PasswordAuthentication=no`, `KbdInteractiveAuthentication=no` | No prompts and no fallback to passwords. |
| Identity | `IdentitiesOnly=yes` with the server-specific key | Prevents accidental use of another key. |
| Host key | `StrictHostKeyChecking=yes` with a pinned central `known_hosts` entry | Prevents host substitution. |
| Forwarding | `ClearAllForwardings=yes` | No tunnels. |
| Terminal | `RequestTTY=no` | No interactive session. |
| Timeouts | `ConnectTimeout=10`, `ServerAliveInterval=5`, `ServerAliveCountMax=2` | Bounded connection and dead-peer detection. |
| Multiplexing | `ControlMaster=no`, `ControlPersist=no` | No persistent shared session that can outlive a probe. |
| Local commands | `PermitLocalCommand=no`, `ProxyCommand=none` | No local execution or proxy indirection. |

Host keys must be enrolled by an Admin through a trusted channel during registration. Runtime `ssh-keyscan` is not acceptable because it trusts the network at first use.

### 8.4 Optional privileged helpers

SMART, LVM, and multipath reads need privileged access on most Linux systems. The recommended pattern is one root-owned helper with an exact subcommand allowlist. The caller cannot supply a device path, a command, or arbitrary arguments.

```text
Defaults:orapulse !requiretty
Defaults:orapulse secure_path=/usr/local/lib/orapulse/bin:/usr/sbin:/usr/bin:/sbin:/bin
Defaults:orapulse env_reset
Defaults:orapulse !setenv
orapulse ALL=(root) NOPASSWD: /usr/local/lib/orapulse/bin/orapulse-helper smart
orapulse ALL=(root) NOPASSWD: /usr/local/lib/orapulse/bin/orapulse-helper lvm
orapulse ALL=(root) NOPASSWD: /usr/local/lib/orapulse/bin/orapulse-helper multipath
```

The helper must:

- Be owned by `root`, mode `0755`, in a root-owned directory that `orapulse` cannot write.
- Accept exactly `smart`, `lvm`, or `multipath` and reject everything else before doing any work.
- Enumerate whole disks from sysfs itself; never accept a path or glob from the caller.
- Use absolute utility paths and argument arrays, never a shell string.
- Apply a per-device and total time limit and a bounded output size.
- Skip virtual, network, loop, optical, and unsupported devices instead of forcing a query.
- Return fixed JSON with a capability status for every device or subsystem, not raw tool text.
- Log only a safe event, device identifier, exit category, and duration through `sudo` or syslog.

The `smart` helper should query whole disks only. Partitions inherit the health of their parent disk and are not separate SMART targets. The `lvm` helper should use fixed JSON reports from `pvs`, `vgs`, and `lvs` with fixed field lists, byte units, and no suffix. The `multipath` helper should query the running `multipathd` through its socket with fixed `show maps json` and `show paths json` requests. If the daemon or utility is absent, the result is `command_missing` or `unsupported`, not an error that fails the whole probe.

### 8.5 Example account and permission commands (review only, not executed)

These commands are examples for a reviewed rollout. They are not run by this document or by the current implementation. Adjust paths and package locations for the distribution.

```bash
# 1. Dedicated system account with no usable password.
sudo useradd --system --user-group --home-dir /var/lib/orapulse --create-home --shell /bin/bash orapulse
sudo passwd -l orapulse

# 2. Root-owned probe and helper directories.
sudo install -d -o root -g root -m 0755 /usr/local/lib/orapulse /usr/local/lib/orapulse/bin
sudo install -o root -g root -m 0755 orapulse-probe /usr/local/lib/orapulse/bin/orapulse-probe
sudo install -o root -g root -m 0755 orapulse-helper /usr/local/lib/orapulse/bin/orapulse-helper

# 3. Restricted SSH directory and key entry. Create the file, then paste the exact entry shown in 8.3.
sudo install -d -o orapulse -g orapulse -m 0700 /var/lib/orapulse/.ssh
sudo install -o orapulse -g orapulse -m 0600 /dev/null /var/lib/orapulse/.ssh/authorized_keys
sudo chown orapulse:orapulse /var/lib/orapulse/.ssh/authorized_keys
sudo chmod 0600 /var/lib/orapulse/.ssh/authorized_keys

# 4. Narrow sudo policy, validated before installation.
sudo install -o root -g root -m 0440 orapulse.sudoers /etc/sudoers.d/orapulse
sudo visudo -cf /etc/sudoers.d/orapulse

# 5. Optional SELinux labeling if the host is enforcing.
sudo restorecon -R -v /usr/local/lib/orapulse
```

The `authorized_keys` entry in section 8.3 already includes the required inner quoting. Validate the exact OpenSSH syntax with `sshd -T` and a test login before the key is enabled.


### 8.6 Interface-level access requirements

| Source | Data provided | Required access | Root | Verification status | Failure state |
|---|---|---|---|---|---|
| `/proc/stat` | CPU jiffies, context switches, boot time | World-readable | No | Verified from procfs semantics; confirm on the target | `permission_denied` or `unsupported` |
| `/proc/meminfo` | Total, available, free, buffers, cache, swap | World-readable | No | Verified from procfs semantics | `permission_denied` |
| `/proc/vmstat` | Page faults, swap in and out, reclaim counters | World-readable | No | Verified from procfs semantics | `permission_denied` |
| `/proc/loadavg` | 1, 5, and 15 minute load averages | World-readable | No | Verified from procfs semantics | `permission_denied` |
| `/proc/uptime` | Uptime and idle time | World-readable | No | Verified from procfs semantics | `permission_denied` |
| `/proc/pressure/*` | Pressure stall information | World-readable when `CONFIG_PSI` is enabled | No | Kernel-dependent; assumed available on modern kernels | `unsupported` |
| `/proc/diskstats` | Per-device I/O counters | World-readable | No | Verified from procfs semantics | `permission_denied` |
| `/proc/self/mountinfo` | Current mount namespace | World-readable | No | Verified from procfs semantics | `permission_denied` |
| `statvfs(2)` / `statfs(2)` | Filesystem capacity, free space, inodes | Path traversal permission for each mount point | No | Verified from VFS semantics; per-mount access can fail | `permission_denied` on that mount |
| `/sys/block` and `/sys/class/block` | Device topology, size, model, serial, queue attributes | Mostly world-readable | No | Assumed; some attributes are root-only on some kernels | `partial` per attribute |
| `/etc/os-release`, `/proc/version`, `/proc/cpuinfo` | OS, kernel, and CPU model information | World-readable | No | Verified from normal Linux layout | `permission_denied` |
| `/etc/machine-id`, `/proc/sys/kernel/random/boot_id` | Stable machine identity and boot generation | World-readable | No | Verified; containers and cloned images need review | `identity_unavailable` |
| `lsblk` | Topology and selected device metadata as JSON | Execute `lsblk`; reads sysfs and udev data | No | Utility-dependent; JSON support requires a recent util-linux | `command_missing` |
| `/proc/net/dev`, `/sys/class/net` | Interface counters, state, MTU, address, speed | World-readable | No | Verified from procfs and sysfs semantics | `partial` |
| `ethtool` | Link speed, duplex, driver details | Some queries need `CAP_NET_ADMIN` | Sometimes | Optional and driver-dependent; assumed restricted | `permission_denied` or `unsupported` |
| `iostat` | Derived disk I/O rates | Execute `iostat`; reads `/proc/diskstats` and sysfs | No | Optional; sysstat package required | `command_missing` |
| `smartctl` | Device SMART health and attributes | Raw device access | Yes on most systems | Tool documentation and device-node permissions; validate per transport | `permission_denied` or `unsupported` |
| `pvs`, `vgs`, `lvs` | LVM physical volumes, volume groups, logical volumes | Device-mapper and LVM metadata access | Yes in common configurations | Assumed; non-root output can be incomplete | `permission_denied` or `command_missing` |
| `multipathd` query | Multipath maps and paths | Access to the multipathd control socket | Yes in default configurations | Assumed; depends on device-mapper multipath setup | `command_missing` or `permission_denied` |
| `/proc/mdstat` and `/sys/block/md*/md` | Software RAID state | World-readable | No | Assumed; optional `mdadm` adds detail | `unsupported` |
| Oracle `V$ASM_*` views | ASM capacity, disks, operations, clients | `SELECT` on the specific `V_$` objects | No operating-system root | View columns partly verified in the repository reference; availability varies by release and container | `insufficient_privileges` or `view_unavailable` |
| Oracle file-location views | Datafile, tempfile, log, FRA, and parameter paths | `SELECT` on the specific views | No operating-system root | View availability verified from Oracle documentation patterns; grants must be tested | `insufficient_privileges` |


### 8.7 Detailed permission matrix

| Metric category | Required account | Required groups | sudo | Root required | Notes |
|---|---|---|---|---|---|
| CPU, load, context switches, steal time | `orapulse` | None | No | No | `/proc/stat` and `/proc/loadavg`. |
| Memory, swap, page faults | `orapulse` | None | No | No | `/proc/meminfo` and `/proc/vmstat`. |
| Filesystem capacity and inodes | `orapulse` | None | No | No | `statvfs` per mount; a mount can fail independently. |
| Disk I/O counters and derived rates | `orapulse` | None | No | No | `/proc/diskstats` and `/sys/block`. |
| Storage topology | `orapulse` | None | No | No | sysfs, `lsblk`, and `findmnt`; serial and model can be partial. |
| SMART health | `orapulse` via helper | None | Exact `orapulse-helper smart` only | Helper executes as root | Whole disks only; unsupported devices report a capability state. |
| LVM inventory | `orapulse` via helper | None | Exact `orapulse-helper lvm` only | Helper executes as root | Fixed JSON reports; no caller paths. |
| Multipath inventory | `orapulse` via helper | None | Exact `orapulse-helper multipath` only | Helper executes as root | Fixed daemon queries; no device access by the caller. |
| Software RAID | `orapulse` | None | Optional helper only | No for `/proc/mdstat`; helper may need root | Phase 1 can report basic state from procfs and sysfs. |
| Network counters and link state | `orapulse` | None | No | No | `/proc/net/dev` and `/sys/class/net`; `ethtool` is optional. |
| ASM capacity and state | Database monitor account | None | No | No | SQL only; `SELECT` on `V_$ASM_*` objects. |
| ASM disk paths and failure groups | Database monitor account | None | No | No | SQL only; output is Admin-only. |
| Direct ASM fallback | ASM privileged account | None | No | No | `SYSASM` or `SYSDBA` over SQL*Net; explicit policy exception. |
| Oracle file-to-storage mapping | Database monitor account | None | No | No | SQL only; optional capability. |

### 8.8 Minimum and optional privileges

**Minimum operating-system privileges**

- One key-authenticated login as `orapulse` with a forced command.
- Read access to `/proc`, `/sys`, `/etc/os-release`, and the mounted filesystem paths that are reachable by the account.
- Execute access to `/usr/local/lib/orapulse/bin/orapulse-probe`.
- No sudo, no root, no supplementary groups, and no access to Oracle Home or ASM device nodes.

**Optional operating-system privileges for advanced storage monitoring**

- Three fixed helper subcommands: `smart`, `lvm`, and `multipath`.
- Root only inside the helper process; the caller cannot choose paths, commands, or arguments.
- The helper must degrade to a capability state when the utility, daemon, device, or transport is unsupported.


**Minimum Oracle privileges for ASM through a database instance**

Grant only the specific views that the enabled capabilities need. The grantor is a DBA, not the application, and the application never runs grants. The `V$` names are synonyms; grant on the underlying `V_$` objects.

```sql
-- Executed by a DBA after review. Placeholder password is not a real credential.
CREATE USER orapulse_monitor IDENTIFIED BY <reviewed-secret>;
GRANT CREATE SESSION TO orapulse_monitor;
GRANT SELECT ON V_$ASM_DISKGROUP_STAT TO orapulse_monitor;
GRANT SELECT ON V_$ASM_DISK_STAT TO orapulse_monitor;
GRANT SELECT ON V_$ASM_OPERATION TO orapulse_monitor;
GRANT SELECT ON V_$ASM_CLIENT TO orapulse_monitor;
GRANT SELECT ON V_$ASM_ATTRIBUTE TO orapulse_monitor;
GRANT SELECT ON V_$ASM_DISKGROUP TO orapulse_monitor;
GRANT SELECT ON V_$ASM_DISK TO orapulse_monitor;
GRANT SELECT ON V_$DATAFILE TO orapulse_monitor;
GRANT SELECT ON V_$TEMPFILE TO orapulse_monitor;
GRANT SELECT ON V_$LOGFILE TO orapulse_monitor;
GRANT SELECT ON V_$LOG TO orapulse_monitor;
GRANT SELECT ON V_$RECOVERY_FILE_DEST TO orapulse_monitor;
GRANT SELECT ON V_$PARAMETER TO orapulse_monitor;
GRANT SELECT ON V_$DIAG_INFO TO orapulse_monitor;
```

The two full discovery views and the file-location views are optional and can be granted only when their capabilities are enabled. Do not grant `SELECT_CATALOG_ROLE`, `DBA`, or `SYSDBA` as a shortcut. Do not connect as `SYS`. The existing collector account can be reused only when the same least-privilege review is completed.

In a multitenant database, grant and test in the container where the collector session connects. Whether `V$ASM_*` rows are populated for a PDB session depends on the release and environment; this is explicitly unverified here. If the database instance exposes no usable ASM rows, the result is `view_unavailable` or `asm_not_configured`, and the optional Mode B path may be evaluated.

**Optional direct ASM privileges**

Mode B requires an ASM authentication mode such as `SYSASM` or `SYSDBA` over SQL*Net. Many ASM releases do not support ordinary fine-grained users in the ASM instance. This is a reviewed exception, not a default. It requires an explicit setting, a separate credential, the existing encrypted-secret storage, fixed SQL, a read-only transaction, row limits, and call timeouts. It does not grant operating-system root.

### 8.9 Verification checklist before enabling a server

1. Confirm the account and forced command with a test login from the collector host.
2. Confirm the probe reports its version and the expected profiles.
3. Confirm CPU, memory, uptime, network, mount, and disk I/O capabilities.
4. Confirm each mount point is readable or explicitly marked `permission_denied`.
5. Confirm SMART, LVM, and multipath are either available or explicitly `unsupported`, `command_missing`, or `permission_denied`.
6. Confirm the host key fingerprint matches the value enrolled by the Admin.
7. Confirm no sudo command other than the three helper subcommands is accepted.
8. Record the observed Linux distribution, kernel, and probe version in the server inventory.

Do not treat a successful SSH login as proof that storage monitoring works. Capability results are the acceptance criteria.


## 9. Required Linux packages and dependencies

The probe must not assume a distribution, a package manager, or a graphical environment. It must work with a small mandatory baseline and enable advanced capabilities only when the required utility and privilege are present. Missing optional utilities are capability states, not collection failures.

### 9.1 Mandatory baseline

| Component | Requirement | Why it is mandatory | Verification |
|---|---|---|---|
| Linux kernel interfaces | Mounted `procfs` at `/proc` and `sysfs` at `/sys` | CPU, memory, network, disk I/O, and topology have no portable alternative. | The probe reports `procfs_missing` or `sysfs_missing` if a required path is absent. |
| Probe runtime | Python 3.8 or later using only the standard library, or a statically linked binary implementing the same contract | The probe must parse procfs and emit bounded JSON without third-party packages. | `command -v python3` and a version check; otherwise the binary profile is required. |
| POSIX shell and coreutils | `/bin/sh`, `install`, `chmod`, `chown`, `umask`, `printf` | Installation, forced-command wrapper, and ownership controls. | Standard base system; verify during rollout. |
| OpenSSH server | Ed25519 keys, `authorized_keys` forced command, `restrict` or equivalent no-forwarding options | The transport and authorization boundary. | `sshd -T`; a test login from the collector. |
| OpenSSH client | On the collector host, with key auth, host-key pinning, and non-interactive options | The collector initiates every connection. | Version and option support checked before registration. |
| `sudo` | Only when SMART, LVM, or multipath helpers are enabled | The helper needs root for those optional reads. | `sudo -n -l` shows only the reviewed commands. |

Python is recommended because OraPulse and its tests are Python, and a single-file standard-library probe is easy to review and sign. Python is not guaranteed on minimal or older images. If it is absent, the supported alternative is a statically linked probe binary with the same JSON contract. Installing Python or a package as part of a collection run is not acceptable.

### 9.2 Strongly recommended utilities

These utilities simplify inventory and improve compatibility, but the probe must fall back to direct procfs and sysfs reads when they are missing.

| Utility | Package family | Use | Fallback |
|---|---|---|---|
| `lsblk` | util-linux | Device topology and selected metadata as JSON | Read `/sys/block`, `/sys/class/block`, and device attributes directly. |
| `findmnt` | util-linux | Mount options and source resolution | Parse `/proc/self/mountinfo`. |
| `ip` | iproute2 | Interface state, addresses, and counters as JSON | Read `/proc/net/dev` and `/sys/class/net`. |

`lsblk --json` is not available on every older util-linux release. The probe must detect the failure and use the sysfs fallback rather than parsing human-readable columns with unstable widths.


### 9.3 Optional advanced storage utilities

| Capability | Utility or service | Minimum practical version | Required privilege | Behavior when absent |
|---|---|---|---|---|
| SMART health | `smartctl` from smartmontools | JSON output support, generally 7.0 or later | Root helper | `command_missing`; disk capacity and I/O remain available. |
| LVM inventory | `pvs`, `vgs`, `lvs` from lvm2 | JSON report support | Root helper | `command_missing`; filesystem metrics remain available. |
| Multipath inventory | `multipathd` and multipath-tools | JSON query support | Root helper | `command_missing` or `unsupported`; path and map detail is absent. |
| Native NVMe health | `nvme-cli` | JSON output support | Root helper | `command_missing`; `smartctl` may still cover the device. |
| Software RAID detail | `mdadm` | Fixed detail output | Root helper for full detail | Basic state remains available from `/proc/mdstat` and sysfs. |
| Link speed and driver detail | `ethtool` | Any version with machine-readable output | Sometimes `CAP_NET_ADMIN` | `permission_denied` or `unsupported`; basic counters remain available. |
| Historical I/O convenience | `iostat` from sysstat | Any version | None for standard counters | `command_missing`; the probe computes rates from `/proc/diskstats`. |

`iostat` is not required. The collector derives rates from monotonic counter deltas, which is more accurate than parsing a utility report and avoids an extra process per interval.

### 9.4 Package name matrix

Package names below are common examples, not a guarantee. Availability and naming differ by release. Verify with the distribution package manager before rollout.

| Component | RHEL, Oracle Linux, Rocky, Alma | Debian, Ubuntu | SUSE | Required |
|---|---|---|---|---|
| Python 3 | `python3` | `python3` | `python3` | Mandatory for the Python probe, otherwise use the binary probe. |
| OpenSSH server | `openssh-server` | `openssh-server` | `openssh` | Mandatory. |
| util-linux | `util-linux` | `util-linux` | `util-linux` | Recommended. |
| iproute2 | `iproute` | `iproute2` | `iproute2` | Recommended. |
| smartmontools | `smartmontools` | `smartmontools` | `smartmontools` | Optional. |
| LVM2 | `lvm2` | `lvm2` | `lvm2` | Optional. |
| Multipath tools | `device-mapper-multipath` | `multipath-tools` | `multipath-tools` | Optional. |
| sysstat | `sysstat` | `sysstat` | `sysstat` | Optional. |
| nvme-cli | `nvme-cli` | `nvme-cli` | `nvme-cli` | Optional. |
| mdadm | `mdadm` | `mdadm` | `mdadm` | Optional. |
| ethtool | `ethtool` | `ethtool` | `ethtool` | Optional. |
| sudo | `sudo` | `sudo` | `sudo` | Mandatory only for privileged helpers. |


### 9.5 Distribution and platform caveats

- **RHEL, Oracle Linux, Rocky, and Alma 7:** OpenSSH 7.4 supports `restrict`; util-linux may predate `lsblk --json`; Python 3 may need a package or module. Verify each item.
- **RHEL, Oracle Linux, Rocky, and Alma 8 and 9:** the baseline is usually present. SELinux enforcing mode can block helper execution or sysfs access until labeled correctly.
- **Ubuntu and Debian:** multipath uses `multipath-tools`; SMART device naming can differ for NVMe and virtual disks. AppArmor can restrict helper execution.
- **SUSE and SLES:** package names and service names differ; `multipathd` may be managed separately. Test the helper and service unit explicitly.
- **Containers:** `/proc` and `/sys` may be namespaced, masked, or read-only. Machine identity may be shared. SMART and LVM are usually not meaningful inside a container. Mark the host-only capabilities as `unsupported` instead of producing misleading values.
- **Virtual and cloud guests:** SMART is frequently unavailable or intentionally hidden. A missing SMART capability is normal and must not make the server unhealthy.
- **Windows:** not covered by this design. Oracle on Windows needs a separate probe implementation and a different privilege model. It is explicitly deferred.

### 9.6 Probe runtime constraints

- The probe uses only the Python standard library. It does not use `pip`, virtual environments, or imports installed at collection time.
- It invokes only fixed utilities through argument arrays, never through a shell string.
- It performs no network access, no package installation, no filesystem writes, and no service control.
- It reads only the sources needed for the requested profile and caps output at the contract limits.
- It emits a stable JSON schema with a `probe_version`; unknown fields are ignored by the collector, and missing required fields produce a parse capability failure.
- Utility output is never returned raw. The probe converts it to fixed fields, bounds text length, and reports an error category.


## 10. Database model proposals

The proposals below follow the existing SQLAlchemy and Alembic rules:

- Primary and foreign keys are 32-character hexadecimal strings from `uuid4().hex`.
- Timestamps are plain `sa.TIMESTAMP(timezone=False)` and store naive UTC.
- Booleans use `db.types.OracleBoolean` with an `IN (0, 1)` check constraint.
- Byte counts use `Numeric(38, 0)`; rates, percentages, and normalized values use `Numeric(38, 6)`.
- Foreign keys that represent ownership use `ondelete="CASCADE"`.
- Check constraints use the existing quoted-uppercase-column style so Oracle 19c DDL remains valid.
- Table, index, and constraint names stay short enough for Oracle and consistent with the `op_` prefix.

Two reviewable migrations are recommended: `0006_server_monitoring` for server inventory and samples, and `0007_asm_storage` for ASM inventory and samples. Neither migration is created or applied by this document.

### 10.1 Entity set

| Table | Role | Tier |
|---|---|---|
| `op_servers` | Registered server, identity, SSH endpoint, observed status | Current inventory |
| `op_server_keys` | Encrypted per-server SSH private key, public key, fingerprint, active state | Configuration |
| `op_target_server_links` | Confirmed association between a database target and a server | Current mapping |
| `op_server_interfaces` | Current network interfaces | Current inventory |
| `op_server_mounts` | Current filesystem mounts and mount identity | Current inventory |
| `op_storage_devices` | Current physical and logical device tree | Current inventory |
| `op_server_collection_runs` | One bounded probe attempt per server and profile | Operational history |
| `op_server_collection_schedules` | Per-server, per-profile cadence and backoff | Scheduling state |
| `op_server_metric_samples` | Historical scalar CPU, memory, filesystem, device, and network values | Time series |
| `op_server_capabilities` | Latest safe availability state per probe capability | Capability state |
| `op_asm_collection_runs` | One bounded ASM SQL collection attempt | Operational history |
| `op_asm_collection_schedules` | Per-target ASM cadence and backoff | Scheduling state |
| `op_asm_disk_groups` | Current ASM disk-group identity and configuration | Current inventory |
| `op_asm_disks` | Current ASM member-disk identity, path, and failure group | Current inventory |
| `op_asm_clients` | Current database clients using each disk group | Current inventory |
| `op_asm_attributes` | Current disk-group attributes | Current inventory |
| `op_asm_metric_samples` | Historical disk-group and disk capacity and I/O values | Time series |
| `op_asm_operation_samples` | Historical rebalance and long-running operation state | Time series |

A dedicated server sample table is preferred over adding a nullable `server_id` to `op_metric_samples`. The existing table has a mandatory target foreign key, a target-centric history API, and a fixed group check constraint. Reusing it would weaken those invariants and mix two scheduling domains. A dedicated ASM sample table is preferred for the same reason: it avoids altering the existing `op_collection_runs` and `op_collection_schedules` group constraints while still using the existing target registry and secret handling.

### 10.2 Identity and dimension rules

- The permanent server identifier is `op_servers.id`. Hostnames, addresses, and probe account names are mutable attributes.
- `machine_id_hash` is a SHA-256 hash of `/etc/machine-id`. It is unique when present and is used to reject accidental duplicate registration. It is not displayed raw.
- `boot_id` is retained for counter-delta validity and reboot detection. It is not a permanent identity.
- A filesystem mount, storage device, network interface, ASM disk group, and ASM disk each receive a stable 32-character identifier in its inventory table. Time-series rows reference that identifier, not a repeated path or label.
- `dimension` remains available for a sub-entity or mode, such as a CPU index or an I/O direction, but it must not carry unbounded text.
- A rename in inventory changes only the displayed label. Historical samples keep referencing the same identifier.
- A machine-id change indicates reinstall, cloning, or image reuse. It requires an Admin decision. Histories are never silently merged.

### 10.3 Server inventory tables

#### `op_servers`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | `String(32)` | No | Primary key, `uuid4().hex`. |
| `display_name` | `String(128)` | No | Unique Admin-facing name. |
| `hostname` | `String(253)` | No | Last reported hostname. |
| `address` | `String(253)` | No | IP address or DNS name used for SSH. No credentials. |
| `ssh_port` | `Integer` | No | Default 22; check 1 to 65535. |
| `account_name` | `String(64)` | No | Default `orapulse`. |
| `enabled` | `OracleBoolean` | No | Admin switch; check `IN (0, 1)`. |
| `status` | `String(32)` | No | `pending`, `active`, `disabled`, `unreachable`, `identity_mismatch`, or `probe_incompatible`. |
| `os_name` | `String(128)` | Yes | From `/etc/os-release`. |
| `os_version` | `String(64)` | Yes | Short version string. |
| `kernel_version` | `String(128)` | Yes | From `/proc/version`. |
| `architecture` | `String(32)` | Yes | Normalized machine architecture. |
| `timezone` | `String(64)` | Yes | Reported system time zone, informational only. |
| `machine_id_hash` | `String(64)` | Yes | SHA-256 hex; unique when present. |
| `boot_id` | `String(64)` | Yes | Current boot generation. |
| `probe_version` | `Integer` | Yes | Last successful probe contract version. |
| `host_key_fingerprint` | `String(128)` | Yes | Pinned SSH host-key fingerprint. |
| `first_seen_at` | `TIMESTAMP` | Yes | First successful identity read. |
| `last_contact_at` | `TIMESTAMP` | Yes | Last successful transport contact. |
| `last_success_at` | `TIMESTAMP` | Yes | Last successful complete profile. |
| `last_error_category` | `String(64)` | Yes | Safe category, never raw stderr. |
| `created_at` | `TIMESTAMP` | No | Creation instant. |
| `updated_at` | `TIMESTAMP` | No | Last metadata change. |

Indexes: unique `display_name`; unique `machine_id_hash`; `status`; `last_success_at`.


#### `op_server_keys`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | `String(32)` | No | Primary key. |
| `server_id` | `String(32)` | No | FK to `op_servers.id`, `ondelete="CASCADE"`. |
| `key_type` | `String(16)` | No | `ed25519`; check constraint. |
| `public_key` | `String(1024)` | No | Safe to display to an Admin. |
| `encrypted_private_key` | `String(2048)` | No | Fernet ciphertext; never returned or logged. |
| `fingerprint` | `String(128)` | No | SHA-256 fingerprint of the public key; unique. |
| `active` | `OracleBoolean` | No | Exactly one active key per server, enforced by the rotation service. |
| `created_at` | `TIMESTAMP` | No | Generation instant. |
| `retired_at` | `TIMESTAMP` | Yes | Set when replaced or revoked. |

Index: `(server_id, active)`; unique `fingerprint`. Key rotation retires the old key and activates the new key in one transaction. The private key is never returned by any API, including to an Admin.


#### `op_target_server_links`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | `String(32)` | No | Primary key. |
| `target_id` | `String(32)` | No | FK to `op_targets.id`, `ondelete="CASCADE"`. |
| `server_id` | `String(32)` | No | FK to `op_servers.id`, `ondelete="CASCADE"`. |
| `association_source` | `String(32)` | No | `manual`, `oracle_host_name`, `machine_id`, or `probe`. |
| `confirmed_at` | `TIMESTAMP` | No | Admin confirmation instant. |
| `confirmed_by_user_id` | `String(32)` | Yes | FK to `op_users.id`, null when the confirming user is removed. |

Unique `(target_id, server_id)`; index `server_id`. Phase 1 permits one link per target. The composite shape allows a later RAC model without dropping the table. A target with no link still collects database metrics; it simply has no server identity.


#### `op_server_interfaces`

| Column | Type | Null | Notes |
|---|---|---|---|
| `server_id` | `String(32)` | No | Composite primary key; FK to `op_servers.id`, cascade. |
| `interface_name` | `String(64)` | No | Composite primary key; bounded kernel name. |
| `mac_address` | `String(32)` | Yes | Normalized lower-case form when available. |
| `mtu` | `Integer` | Yes | Current MTU. |
| `speed_mbps` | `Numeric(38, 0)` | Yes | Reported link speed when available. |
| `operstate` | `String(16)` | Yes | Normalized `up`, `down`, or `unknown`. |
| `is_loopback` | `OracleBoolean` | No | Check `IN (0, 1)`. |
| `first_seen_at` | `TIMESTAMP` | No | First observation. |
| `last_seen_at` | `TIMESTAMP` | No | Last observation. |
| `present` | `OracleBoolean` | No | Cleared when the interface disappears. |

Index: `(server_id, present)`. Interface counters are time-series samples, not columns in this table.


#### `op_server_mounts`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | `String(32)` | No | Primary key. |
| `server_id` | `String(32)` | No | FK to `op_servers.id`, cascade. |
| `mount_key` | `String(64)` | No | SHA-256 hex of canonical mount point, device, and filesystem type. |
| `mount_point` | `String(1024)` | No | Bounded path. |
| `device_path` | `String(1024)` | No | Source from mountinfo, bounded. |
| `fs_type` | `String(32)` | No | Ext4, xfs, nfs, tmpfs, and so on. |
| `mount_options` | `String(1024)` | Yes | Bounded relevant options; never raw unbounded text. |
| `read_only` | `OracleBoolean` | No | Derived from mount flags. |
| `first_seen_at` | `TIMESTAMP` | No | First observation. |
| `last_seen_at` | `TIMESTAMP` | No | Last observation. |
| `present` | `OracleBoolean` | No | Cleared when unmounted. |
| `is_network` | `OracleBoolean` | No | Network filesystem; excluded from local capacity totals. |
| `is_pseudo` | `OracleBoolean` | No | Kernel pseudo filesystem; excluded from local capacity totals. |

Unique `(server_id, mount_key)`; index `(server_id, present)`. Capacity, available space, and inode values are samples keyed by `entity_id = op_server_mounts.id`. Long paths are never indexed or duplicated into history.


#### `op_storage_devices` and `op_storage_device_links`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | `String(32)` | No | Primary key. |
| `server_id` | `String(32)` | No | FK to `op_servers.id`, cascade. |
| `device_key` | `String(64)` | No | Stable hash from WWN, serial, or a documented fallback. |
| `kernel_name` | `String(64)` | Yes | `sda`, `nvme0n1`, `dm-0`, `md0`, and so on. |
| `display_name` | `String(128)` | Yes | Mapper or model label. |
| `device_type` | `String(16)` | No | `disk`, `partition`, `lvm_pv`, `lvm_vg`, `lvm_lv`, `mpath`, `mpath_path`, `md`, `crypt`, `loop`, `zvol`, or `other`. |
| `size_bytes` | `Numeric(38, 0)` | Yes | Current reported size. |
| `model` | `String(128)` | Yes | Admin-only. |
| `serial` | `String(128)` | Yes | Admin-only; may be absent or virtual. |
| `wwn` | `String(64)` | Yes | Admin-only when present. |
| `rotational` | `OracleBoolean` | Yes | False for solid-state or unknown virtual devices. |
| `removable` | `OracleBoolean` | Yes | Current attribute. |
| `read_only` | `OracleBoolean` | Yes | Current attribute. |
| `first_seen_at` | `TIMESTAMP` | No | First observation. |
| `last_seen_at` | `TIMESTAMP` | No | Last observation. |
| `present` | `OracleBoolean` | No | Cleared when the device disappears. |

Unique `(server_id, device_key)`; index `(server_id, device_type)` and `(server_id, present)`. The device graph uses a link table because LVM and multipath are not single-parent trees:


| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | `String(32)` | No | Primary key. |
| `parent_id` | `String(32)` | No | FK to `op_storage_devices.id`, cascade. |
| `child_id` | `String(32)` | No | FK to `op_storage_devices.id`, cascade. |
| `relationship` | `String(16)` | No | `contains`, `backs`, `path_of`, or `member_of`. |

Unique `(parent_id, child_id, relationship)`; index `child_id`. A device cannot link to itself. The API returns nodes and edges, and the UI must not sum capacity across layers.


#### `op_server_collection_runs`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | `String(32)` | No | Primary key. |
| `server_id` | `String(32)` | No | FK to `op_servers.id`, cascade. |
| `profile` | `String(16)` | No | `fast`, `io`, `storage`, `inventory`, or `health`; check constraint. |
| `started_at` | `TIMESTAMP` | No | Collector start instant, naive UTC. |
| `finished_at` | `TIMESTAMP` | No | Collector finish instant, naive UTC. |
| `duration_ms` | `Integer` | No | Bounded wall duration. |
| `status` | `String(16)` | No | `success`, `partial`, or `failed`. |
| `error_category` | `String(64)` | Yes | Safe category, not stderr. |
| `metrics_count` | `Integer` | No | Persisted sample count. |
| `probe_version` | `Integer` | Yes | Contract version reported by the probe. |
| `source_wall_time` | `TIMESTAMP` | Yes | Probe wall clock for skew detection. |
| `clock_skew_ms` | `Integer` | Yes | Collector minus source instant, bounded. |
| `boot_id` | `String(64)` | Yes | Boot generation used for counter-delta validity. |

Indexes: `(server_id, profile, started_at)`, `finished_at`, `(server_id, boot_id)`. A run row is written even when parsing fails, so failures are visible without inventing samples.

#### `op_server_collection_schedules`

| Column | Type | Null | Notes |
|---|---|---|---|
| `server_id` | `String(32)` | No | Composite primary key; FK to `op_servers.id`, cascade. |
| `profile` | `String(16)` | No | Composite primary key; same values as the run table. |
| `last_success_at` | `TIMESTAMP` | Yes | Last complete success. |
| `consecutive_failures` | `Integer` | No | Check `>= 0`. |
| `next_attempt_at` | `TIMESTAMP` | No | Next eligible instant. |
| `last_duration_ms` | `Integer` | Yes | Last observed duration. |
| `last_error_category` | `String(64)` | Yes | Safe category. |

Index: `next_attempt_at`. Scheduling is per server and profile, so a failing `storage` profile does not delay `fast` metrics.


#### `op_server_metric_samples`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | `String(32)` | No | Primary key. |
| `server_id` | `String(32)` | No | FK to `op_servers.id`, cascade. |
| `run_id` | `String(32)` | No | FK to `op_server_collection_runs.id`, cascade. |
| `sample_key` | `String(64)` | No | SHA-256 of run, metric, entity, and dimension; unique with `run_id`. |
| `metric_key` | `String(128)` | No | Stable catalog key such as `cpu.usage_pct`. |
| `entity_type` | `String(16)` | No | `server`, `interface`, `device`, or `mount`; per-core CPU uses a `cpuN` dimension. |
| `entity_id` | `String(32)` | Yes | Stable inventory identifier; null only for server-level metrics. |
| `dimension` | `String(128)` | Yes | Bounded sub-entity or mode. |
| `metric_kind` | `String(16)` | No | `gauge`, `counter`, or `derived`; check constraint. |
| `value` | `Numeric(38, 6)` | Yes | Normalized value; null is never treated as zero. |
| `raw_value` | `Numeric(38, 0)` | Yes | Raw counter or byte value when applicable. |
| `unit` | `String(32)` | No | Normalized unit. |
| `raw_unit` | `String(32)` | No | Source unit. |
| `source` | `String(64)` | No | `proc.stat`, `proc.meminfo`, `sys.block`, `statvfs`, `smartctl`, `lvm`, `multipath`, or `probe.derived`. |
| `quality` | `String(16)` | No | `ok`, `partial`, `stale`, `invalid`, or `counter_reset`. |
| `sampled_at` | `TIMESTAMP` | No | Collector-normalized naive UTC instant. |

Indexes: `(server_id, metric_key, dimension, sampled_at)`, `(server_id, entity_type, entity_id, sampled_at)`, `sampled_at` for retention, and `run_id`. The polymorphic `entity_id` deliberately has no database foreign key; the persistence service validates it against the matching inventory table before insert.

The sample row never contains a path, model, serial, failure group, mount option, or other static inventory text. Those belong to the inventory tables and are joined by identifier.


#### `op_server_capabilities`

| Column | Type | Null | Notes |
|---|---|---|---|
| `server_id` | `String(32)` | No | Composite primary key; FK to `op_servers.id`, cascade. |
| `capability_key` | `String(64)` | No | Composite primary key; namespaced by profile, for example `storage.smart`. |
| `status` | `String(32)` | No | `available`, `partial`, `permission_denied`, `command_missing`, `unsupported`, `procfs_missing`, `sysfs_missing`, `timeout`, `identity_unavailable`, `parse_error`, `unreachable`, or `probe_incompatible`. |
| `error_category` | `String(64)` | Yes | Safe category. |
| `checked_at` | `TIMESTAMP` | No | Last probe check. |

The capability table is current state, not history. It lets the API explain a missing chart without returning raw errors or pretending the value is zero.


### 10.4 ASM inventory and time-series tables

ASM collection is target-scoped because it is collected through Oracle SQL. A target can be a database target using Mode A or a dedicated ASM target using Mode B. The same tables support both; `source_mode` records which path produced the row.

#### `op_asm_collection_runs`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | `String(32)` | No | Primary key. |
| `target_id` | `String(32)` | No | FK to `op_targets.id`, cascade. |
| `run_kind` | `String(16)` | No | `capacity`, `inventory`, or `operation`. |
| `started_at` | `TIMESTAMP` | No | Collector start instant. |
| `finished_at` | `TIMESTAMP` | No | Collector finish instant. |
| `duration_ms` | `Integer` | No | Bounded duration. |
| `status` | `String(16)` | No | `success`, `partial`, or `failed`. |
| `error_category` | `String(64)` | Yes | Safe category. |
| `metrics_count` | `Integer` | No | Persisted sample count. |

Indexes: `(target_id, run_kind, started_at)`, `finished_at`.

#### `op_asm_collection_schedules`

| Column | Type | Null | Notes |
|---|---|---|---|
| `target_id` | `String(32)` | No | Composite primary key; FK to `op_targets.id`, cascade. |
| `run_kind` | `String(16)` | No | Composite primary key. |
| `last_success_at` | `TIMESTAMP` | Yes | Last complete success. |
| `consecutive_failures` | `Integer` | No | Check `>= 0`. |
| `next_attempt_at` | `TIMESTAMP` | No | Next eligible instant. |
| `last_duration_ms` | `Integer` | Yes | Last duration. |
| `last_error_category` | `String(64)` | Yes | Safe category. |

Index: `next_attempt_at`. Capacity, inventory, and operation collection have separate cadences and backoff.


#### `op_asm_disk_groups`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | `String(32)` | No | Primary key. |
| `target_id` | `String(32)` | No | FK to `op_targets.id`, cascade. |
| `asm_name` | `String(128)` | No | Disk-group name from `NAME`. |
| `group_number` | `Integer` | Yes | Observed number; can change after mount. |
| `state` | `String(32)` | Yes | Normalized mount state. |
| `redundancy` | `String(32)` | Yes | `EXTERN`, `NORMAL`, `HIGH`, or `FLEX`. |
| `compatibility` | `String(32)` | Yes | ASM compatibility string. |
| `database_compatibility` | `String(32)` | Yes | Database compatibility string. |
| `sector_size` | `Integer` | Yes | Physical sector size when reported. |
| `logical_sector_size` | `Integer` | Yes | Logical sector size when reported. |
| `block_size` | `Integer` | Yes | Allocation block size when reported. |
| `allocation_unit_size` | `Integer` | Yes | Allocation unit size when reported. |
| `voting_files` | `OracleBoolean` | Yes | Whether the group stores voting files. |
| `source_mode` | `String(16)` | No | `database` or `asm`. |
| `first_seen_at` | `TIMESTAMP` | No | First observation. |
| `last_seen_at` | `TIMESTAMP` | No | Last observation. |
| `present` | `OracleBoolean` | No | Cleared when the group disappears. |

Unique `(target_id, asm_name)`; index `(target_id, present)` and `(target_id, state)`. Capacity values are not stored here; they are samples keyed by `entity_id = op_asm_disk_groups.id`.


#### `op_asm_disks`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | `String(32)` | No | Primary key. |
| `target_id` | `String(32)` | No | FK to `op_targets.id`, cascade. |
| `disk_group_id` | `String(32)` | Yes | FK to `op_asm_disk_groups.id`, cascade; null for candidate disks. |
| `disk_key` | `String(64)` | No | Stable hash of name, path, and group identity. |
| `disk_number` | `Integer` | Yes | Observed disk number. |
| `asm_name` | `String(128)` | Yes | Disk name, often `DISK_N`. |
| `path` | `String(1024)` | Yes | Admin-only device path. |
| `failgroup` | `String(128)` | Yes | Admin-only failure group. |
| `mount_status` | `String(32)` | Yes | Normalized mount status. |
| `header_status` | `String(32)` | Yes | Normalized header status. |
| `mode_status` | `String(32)` | Yes | Normalized mode status. |
| `state` | `String(32)` | Yes | Normalized disk state. |
| `os_mb` | `Numeric(38, 0)` | Yes | Operating-system size when reported. |
| `sector_size` | `Integer` | Yes | Physical sector size. |
| `logical_sector_size` | `Integer` | Yes | Logical sector size. |
| `voting_file` | `OracleBoolean` | Yes | Whether the disk holds a voting file. |
| `first_seen_at` | `TIMESTAMP` | No | First observation. |
| `last_seen_at` | `TIMESTAMP` | No | Last observation. |
| `present` | `OracleBoolean` | No | Cleared when the disk disappears. |

Unique `(target_id, disk_key)`; index `(disk_group_id, present)` and `(target_id, present)`. Path and failure-group text are never copied into samples.


#### `op_asm_metric_samples`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | `String(32)` | No | Primary key. |
| `target_id` | `String(32)` | No | FK to `op_targets.id`, cascade. |
| `run_id` | `String(32)` | No | FK to `op_asm_collection_runs.id`, cascade. |
| `sample_key` | `String(64)` | No | SHA-256 of run and a stable sample identity; unique with `run_id`. |
| `disk_group_id` | `String(32)` | Yes | FK to `op_asm_disk_groups.id`, cascade. |
| `disk_id` | `String(32)` | Yes | FK to `op_asm_disks.id`, cascade. |
| `metric_key` | `String(128)` | No | Stable ASM catalog key. |
| `metric_kind` | `String(16)` | No | `gauge`, `counter`, or `derived`. |
| `value` | `Numeric(38, 6)` | Yes | Normalized value. |
| `raw_value` | `Numeric(38, 0)` | Yes | Raw counter when applicable. |
| `unit` | `String(32)` | No | Normalized unit. |
| `raw_unit` | `String(32)` | No | Source unit. |
| `quality` | `String(16)` | No | `ok`, `partial`, `stale`, `invalid`, or `counter_reset`. |
| `sampled_at` | `TIMESTAMP` | No | Collector-normalized naive UTC. |

Indexes: `(target_id, metric_key, sampled_at)`, `(disk_group_id, metric_key, sampled_at)`, `(disk_id, metric_key, sampled_at)`, `sampled_at` for retention, and `run_id`. At least one of `disk_group_id` and `disk_id` is present for entity metrics; neither is present for a target-wide metric.


#### `op_asm_operation_samples`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | `String(32)` | No | Primary key. |
| `target_id` | `String(32)` | No | FK to `op_targets.id`, cascade. |
| `run_id` | `String(32)` | No | FK to `op_asm_collection_runs.id`, cascade. |
| `sample_key` | `String(64)` | No | SHA-256 of run and a stable sample identity; unique with `run_id`. |
| `disk_group_id` | `String(32)` | Yes | FK to `op_asm_disk_groups.id`, cascade. |
| `operation` | `String(32)` | Yes | Normalized operation name. |
| `state` | `String(32)` | Yes | Normalized operation state. |
| `power` | `Integer` | Yes | Requested power. |
| `actual` | `Integer` | Yes | Actual power. |
| `sofar` | `Numeric(38, 0)` | Yes | Completed work units. |
| `est_work` | `Numeric(38, 0)` | Yes | Estimated total work. |
| `est_rate` | `Numeric(38, 3)` | Yes | Estimated work rate. |
| `est_minutes` | `Numeric(38, 0)` | Yes | Estimated minutes remaining. |
| `progress_pct` | `Numeric(9, 4)` | Yes | Derived only when `est_work` is positive. |
| `had_error` | `OracleBoolean` | No | True when the source row carries an error marker. |
| `sampled_at` | `TIMESTAMP` | No | Collector-normalized naive UTC. |

Indexes: `(target_id, sampled_at)`, `(disk_group_id, sampled_at)`. Raw error text is never stored; `had_error` and the capability state are safe summaries.

#### `op_asm_clients` and `op_asm_attributes`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | `String(32)` | No | Primary key. |
| `target_id` | `String(32)` | No | FK to `op_targets.id`, cascade. |
| `disk_group_id` | `String(32)` | Yes | FK to `op_asm_disk_groups.id`, cascade. |
| `db_name` | `String(128)` | Yes | Client database name. |
| `instance_name` | `String(128)` | Yes | Client instance name. |
| `status` | `String(32)` | Yes | Client status. |
| `software_version` | `String(32)` | Yes | Client software version. |
| `compatible_version` | `String(32)` | Yes | Compatibility version. |
| `cluster_name` | `String(128)` | Yes | Cluster name when reported. |
| `first_seen_at` | `TIMESTAMP` | No | First observation. |
| `last_seen_at` | `TIMESTAMP` | No | Last observation. |
| `present` | `OracleBoolean` | No | Cleared when the client disappears. |

Unique `(target_id, disk_group_id, db_name, instance_name)`; index `disk_group_id`.

Attributes use the same table shape with `attribute_name`, `value` (`String(1024)`), `attribute_type`, and `read_only`, and a unique key on `(target_id, disk_group_id, attribute_name)`.


### 10.5 Retention, indexing, and aggregation

**Inventory lifecycle**

- Inventory rows are never overwritten with a new identity. A device, mount, interface, disk group, or disk that disappears is marked `present = false` and keeps its last-seen time.
- Inventory is not automatically purged. A purge would cascade into referenced history and would silently break long-range charts. Admin-initiated cleanup may remove absent inventory only after the related samples have exceeded retention and the action is explicitly confirmed.
- A repeated observation updates the existing row through its natural key. It never inserts a duplicate inventory row.

**Time-series retention**

- Server samples default to 90 days, matching `metrics_retention_days`. Use a separate `server_metrics_retention_days` setting so server storage can be tuned independently.
- ASM samples default to 90 days with `asm_metrics_retention_days`. Operation samples can use the same cutoff; they are low volume.
- Cleanup is one bounded batch per table per request, ordered by time and identifier, following `MetricHistoryRepository`. There is no hidden automatic deletion scheduler.
- Delete empty run rows only after all child samples are gone. Never delete a run that still has samples.

**Indexes**

- Every history index leads with the owning identifier and includes the time column: `(server_id, metric_key, dimension, sampled_at)` and `(target_id, metric_key, sampled_at)`.
- Add the entity index for per-device and per-mount charts: `(server_id, entity_type, entity_id, sampled_at)`.
- Keep the retention index on `sampled_at` and the run index on `run_id`.
- Do not index long paths, mount options, serial numbers, or failure groups. Those columns are display-only inventory.
- Start without Oracle partitioning. If volume requires it, add interval partitioning by `sampled_at` month with local indexes in a separate reviewed migration. Do not add partitioning in the first migration.

**Duplicate prevention**

- Add a non-null `sample_key` (`String(64)`, SHA-256 of run id, metric key, entity id or a fixed sentinel, and dimension or a fixed sentinel) and a unique key on `(run_id, sample_key)` for server samples and the ASM equivalent. This avoids Oracle multiple-null uniqueness semantics and makes a retried persistence step idempotent.
- The scheduler owns one active lease and one in-flight future per `(owner, profile)` or `(target, run_kind)`. It must not launch a second probe while the first is pending for the same key.
- A probe that times out is recorded as failed; its partial output is discarded rather than merged with a later run.

**Aggregation**

- Phase 1 uses read-time downsampling consistent with the existing history service: bounded buckets, gauge average/minimum/maximum, and counter-derived rate average/maximum. Do not downsample a partial page across a time range.
- Store rates as derived values and keep the raw counter in `raw_value`. A reboot or boot-id change produces `counter_reset`, not a large negative spike.
- A later phase may add hourly and daily rollup tables. Those tables must be rebuildable from raw samples and must not become the only source of truth.

**Clock and rate rules**

- `sampled_at` is the collector-normalized UTC instant. The probe wall time and computed skew are stored on the run row for diagnosis.
- Rates use monotonic time within one boot generation. If the boot id changes between samples, skip the delta and mark `counter_reset`.
- Never compare wall clocks from two servers to compute a rate. Never use a local timezone in persistence.

### 10.6 Migration and test obligations

- Create `0006_server_monitoring` and `0007_asm_storage` with Alembic after the models are reviewed. Do not hand-edit tables.
- Add Oracle-dialect DDL assertions for every new boolean, check constraint, timestamp type, and index in `tests/test_migrations.py`.
- Verify that `op_server_metric_samples` and `op_asm_metric_samples` compile to plain `TIMESTAMP(6)` and that `OracleBoolean` compiles to the existing numeric pattern.
- Verify cascade behavior for server deletion, target deletion, and key retirement with SQLite tests plus Oracle compile tests.
- Do not claim a migration was applied. The current document is a design proposal only.



## 11. API design and response examples

All endpoints are under `/api/v1`, return JSON, and use ISO-8601 UTC timestamps with a `Z` suffix. The API reads only central persisted state. It never opens an SSH connection or an Oracle connection during a request. Collection failures are represented in capability and coverage fields, not as raw tool or database errors.

### 11.1 Authorization and sensitivity

| Data | Default role | Reason |
|---|---|---|
| Server inventory, addresses, account names, host keys | Admin | Infrastructure topology and access metadata. |
| Storage topology, device paths, serials, WWNs, mount options | Admin | Highly sensitive host layout. |
| Filesystem paths and utilization labels | Admin | Paths can reveal application and data layout. |
| Server CPU, memory, network, and disk time series with opaque entity IDs | Viewer | Numeric health history without path text. |
| ASM inventory, paths, failure groups, clients, attributes | Admin | Storage infrastructure and Oracle topology. Numeric ASM capacity history without names or paths may be Viewer. |
| Fleet-level aggregate counts and health summaries | Viewer | Added to the existing overview response, not a raw host inventory. |

All mutations require Admin plus CSRF. Every request is authenticated except health and login. Viewer access must not be widened by returning a path field inside a numeric time-series response.

### 11.2 Endpoint catalog

| Method | Path | Role | Purpose | Bounds and notes |
|---|---|---|---|---|
| `GET` | `/api/v1/servers` | Admin | Server inventory | `limit` 1 to 200, default 50; `cursor`; `include_retired` default false. |
| `POST` | `/api/v1/servers` | Admin + CSRF | Register a server and generate its keypair | Returns public key and fingerprint only. |
| `GET` | `/api/v1/servers/{server_id}` | Admin | Server details and identity | No private key material. |
| `PATCH` | `/api/v1/servers/{server_id}` | Admin + CSRF | Update display name, address, port, account, enabled state | Does not rotate the key implicitly. |
| `DELETE` | `/api/v1/servers/{server_id}` | Admin + CSRF | Remove a server and cascade its inventory and history | Targets are not deleted; links are removed. |
| `POST` | `/api/v1/servers/{server_id}/test` | Admin + CSRF | Fixed connection and capability test | Bounded timeout; returns capability states. |
| `POST` | `/api/v1/servers/{server_id}/rotate-key` | Admin + CSRF | Generate and activate a new key, retire the old one | Old key is not returned. |
| `GET` | `/api/v1/servers/{server_id}/storage` | Admin | Current device and mount graph | `limit` 1 to 500 nodes; `max_depth` 1 to 8. |
| `GET` | `/api/v1/servers/{server_id}/filesystems` | Admin | Current filesystem utilization | Latest sample per mount; no arbitrary time scan. |
| `GET` | `/api/v1/servers/{server_id}/metrics` | Viewer | Server metric history | Same bounds as existing metric history: 24 keys, 30 days, 2000 points, cursor. |
| `GET` | `/api/v1/servers/{server_id}/disks/io` | Viewer | Disk I/O history with opaque device IDs | 24 keys or fixed I/O set; 30 days; 2000 points. |
| `GET` | `/api/v1/asm/{target_id}/disk-groups` | Admin | Current ASM disk-group capacity and health | Latest per group; `include_retired` default false. |
| `GET` | `/api/v1/asm/{target_id}/disks` | Admin | Current ASM disks and states | `limit` 1 to 500; `group_id` filter; paths Admin-only. |
| `GET` | `/api/v1/asm/{target_id}/operations` | Admin | Active and recent ASM operations | `limit` 1 to 100; latest sample per group. |
| `GET` | `/api/v1/asm/{target_id}/metrics` | Viewer | ASM capacity and I/O history | Same history bounds; no paths or failure groups. |

`target_id` in the ASM routes is a registered OraPulse target identifier. Mode A uses the database target; Mode B uses the dedicated ASM target. The response reports `source_mode` so the UI can explain the source.


### 11.3 Server inventory response

`GET /api/v1/servers?limit=50`

```json
{
  "items": [
    {
      "id": "0123456789abcdef0123456789abcdef",
      "display_name": "db-node-01",
      "hostname": "db-node-01.example.invalid",
      "address": "203.0.113.21",
      "ssh_port": 22,
      "account_name": "orapulse",
      "enabled": true,
      "status": "active",
      "os": {
        "name": "Oracle Linux Server",
        "version": "9.4",
        "kernel": "5.14.0-427",
        "architecture": "x86_64"
      },
      "probe_version": 1,
      "last_contact_at": "2026-12-01T10:00:03Z",
      "last_success_at": "2026-12-01T10:00:03Z",
      "capability_summary": {
        "available": 12,
        "partial": 1,
        "unavailable": 2
      }
    }
  ],
  "next_cursor": null,
  "has_more": false
}
```

`GET /api/v1/servers/{server_id}` adds identity, links, capability detail, and the latest run state:

```json
{
  "id": "0123456789abcdef0123456789abcdef",
  "display_name": "db-node-01",
  "identity": {
    "hostname": "db-node-01.example.invalid",
    "machine_id_hash": "a4f1c2d3e5b60789a1b2c3d4e5f60789a1b2c3d4e5f60789a1b2c3d4e5f60789",
    "boot_id": "8f3c1d2e-1234-5678-9abc-def012345678",
    "probe_version": 1
  },
  "ssh": {
    "address": "203.0.113.21",
    "port": 22,
    "account": "orapulse",
    "host_key_fingerprint": "SHA256:PLACEHOLDER_FINGERPRINT"
  },
  "links": [
    {
      "target_id": "abcdefabcdefabcdefabcdefabcdefab",
      "display_name": "ORCL",
      "association_source": "manual",
      "confirmed_at": "2026-11-30T08:00:00Z"
    }
  ],
  "capabilities": [
    {
      "key": "fast.cpu",
      "status": "available",
      "checked_at": "2026-12-01T10:00:03Z"
    },
    {
      "key": "storage.smart",
      "status": "permission_denied",
      "error_category": "helper_not_allowed",
      "checked_at": "2026-12-01T10:00:05Z"
    }
  ],
  "last_runs": [
    {
      "profile": "fast",
      "status": "success",
      "finished_at": "2026-12-01T10:00:03Z",
      "duration_ms": 812
    }
  ]
}
```

### 11.4 Storage inventory and filesystem utilization

`GET /api/v1/servers/{server_id}/storage?max_depth=8&limit=500`

```json
{
  "server_id": "0123456789abcdef0123456789abcdef",
  "sampled_at": "2026-12-01T10:00:05Z",
  "nodes": [
    {
      "id": "11111111111111111111111111111111",
      "kind": "disk",
      "name": "sda",
      "size_bytes": 480103981056,
      "model": "PLACEHOLDER_MODEL",
      "serial_present": true,
      "rotational": false,
      "present": true
    },
    {
      "id": "22222222222222222222222222222222",
      "kind": "partition",
      "name": "sda1",
      "size_bytes": 1073741824,
      "present": true
    },
    {
      "id": "33333333333333333333333333333333",
      "kind": "lvm_lv",
      "name": "vg_u01-lv_u01",
      "size_bytes": 214748364800,
      "present": true
    },
    {
      "id": "44444444444444444444444444444444",
      "kind": "filesystem",
      "name": "/u01",
      "fs_type": "xfs",
      "is_network": false,
      "is_pseudo": false,
      "latest": {
        "total_bytes": 214748364800,
        "free_bytes": 64424509440,
        "available_bytes": 60129542144,
        "used_bytes": 150323855360,
        "used_pct": 70.0,
        "inode_used_pct": 12.4,
        "read_only": false
      }
    }
  ],
  "edges": [
    { "from": "11111111111111111111111111111111", "to": "22222222222222222222222222222222", "relationship": "contains" },
    { "from": "22222222222222222222222222222222", "to": "33333333333333333333333333333333", "relationship": "backs" },
    { "from": "33333333333333333333333333333333", "to": "44444444444444444444444444444444", "relationship": "contains" }
  ],
  "capabilities": [
    { "key": "storage.topology", "status": "available" },
    { "key": "storage.lvm", "status": "available" }
  ]
}
```

`GET /api/v1/servers/{server_id}/filesystems`

```json
{
  "server_id": "0123456789abcdef0123456789abcdef",
  "sampled_at": "2026-12-01T10:00:05Z",
  "items": [
    {
      "mount_id": "44444444444444444444444444444444",
      "mount_point": "/u01",
      "fs_type": "xfs",
      "read_only": false,
      "is_network": false,
      "is_pseudo": false,
      "capacity": {
        "total_bytes": 214748364800,
        "free_bytes": 64424509440,
        "available_bytes": 60129542144,
        "reserved_bytes": 4294967296,
        "used_bytes": 150323855360,
        "used_pct": 70.0
      },
      "inodes": {
        "total": 104857600,
        "free": 91800000,
        "used": 13057600,
        "used_pct": 12.4
      },
      "quality": "ok"
    }
  ],
  "capabilities": [
    { "key": "storage.filesystem", "status": "available" }
  ]
}
```

Filesystem `used_pct` follows the catalog denominator `used + available`, not `total`. A mount that cannot be read is returned with `quality` set to `permission_denied` or `timeout` and null capacity fields, never with zeros.


### 11.5 Server metric and disk I/O history

`GET /api/v1/servers/{server_id}/metrics?keys=cpu.usage_pct&keys=memory.used_pct&from=2026-12-01T00:00:00Z&to=2026-12-01T12:00:00Z&limit=2000`

```json
{
  "server_id": "0123456789abcdef0123456789abcdef",
  "start": "2026-12-01T00:00:00Z",
  "end": "2026-12-01T12:00:00Z",
  "interval_seconds": 0,
  "max_points_per_series": 2000,
  "next_before": null,
  "next_before_id": null,
  "has_more": false,
  "capabilities": [
    { "key": "fast.cpu", "status": "available" },
    { "key": "fast.memory", "status": "available" }
  ],
  "series": [
    {
      "key": "cpu.usage_pct",
      "entity": { "type": "server", "id": null },
      "dimension": null,
      "unit": "percent",
      "kind": "gauge",
      "expected_interval_seconds": 15,
      "points": [
        {
          "sampled_at": "2026-12-01T10:00:00Z",
          "value": 12.5,
          "raw_value": null,
          "unit": "percent",
          "raw_unit": "percent",
          "kind": "gauge",
          "quality": "ok",
          "dimension": null
        }
      ]
    },
    {
      "key": "memory.used_pct",
      "entity": { "type": "server", "id": null },
      "dimension": null,
      "unit": "percent",
      "kind": "gauge",
      "expected_interval_seconds": 15,
      "points": []
    }
  ]
}
```

`GET /api/v1/servers/{server_id}/disks/io?device_id=...&from=...&to=...` returns the same envelope with a fixed I/O key set. Device paths are not present; `device_id` is the opaque inventory identifier:

```json
{
  "server_id": "0123456789abcdef0123456789abcdef",
  "device_id": "11111111111111111111111111111111",
  "start": "2026-12-01T00:00:00Z",
  "end": "2026-12-01T12:00:00Z",
  "interval_seconds": 0,
  "next_before": null,
  "next_before_id": null,
  "has_more": false,
  "series": [
    { "key": "server.disk.read_bytes", "unit": "bytes/second", "kind": "gauge", "expected_interval_seconds": 60, "points": [] },
    { "key": "server.disk.write_bytes", "unit": "bytes/second", "kind": "gauge", "expected_interval_seconds": 60, "points": [] },
    { "key": "server.disk.await_ms", "unit": "milliseconds", "kind": "gauge", "expected_interval_seconds": 60, "points": [] }
  ]
}
```

Counter-derived rates use `kind: gauge` in the response because the stored value is already a rate. The raw counter remains in `raw_value` on the persisted sample. A reboot produces points with `quality: counter_reset` and a null value rather than a negative spike.


### 11.6 ASM responses

`GET /api/v1/asm/{target_id}/disk-groups`

```json
{
  "target_id": "abcdefabcdefabcdefabcdefabcdefab",
  "source_mode": "database",
  "sampled_at": "2026-12-01T10:00:05Z",
  "items": [
    {
      "group_id": "55555555555555555555555555555555",
      "name": "DATA",
      "state": "MOUNTED",
      "redundancy": "NORMAL",
      "capacity": {
        "total_bytes": 2199023255552,
        "free_bytes": 549755813888,
        "used_bytes": 1649267441664,
        "used_pct": 75.0
      },
      "usable_file_bytes": 274877906944,
      "required_mirror_free_bytes": 274877906944,
      "offline_disks": 0,
      "mounted": true,
      "healthy": true,
      "quality": "ok"
    }
  ],
  "capabilities": [
    { "key": "asm.capacity", "status": "available" }
  ]
}
```

`usable_file_bytes` is signed. A negative value is returned unchanged and paired with a warning state; it is never clamped to zero or replaced by free capacity. `used_pct` is raw capacity utilization, not usable-file utilization.

`GET /api/v1/asm/{target_id}/disks?group_id=...&limit=500`

```json
{
  "target_id": "abcdefabcdefabcdefabcdefabcdefab",
  "source_mode": "database",
  "sampled_at": "2026-12-01T10:00:05Z",
  "items": [
    {
      "disk_id": "66666666666666666666666666666666",
      "group_id": "55555555555555555555555555555555",
      "name": "DATA_0001",
      "path": "/dev/oracleasm/disks/DATA1",
      "failgroup": "DATA_0001",
      "state": "NORMAL",
      "mount_status": "CACHED",
      "header_status": "MEMBER",
      "mode_status": "ONLINE",
      "capacity": {
        "total_bytes": 549755813888,
        "free_bytes": 137438953472
      },
      "io": {
        "read_bytes_per_sec": 1048576,
        "write_bytes_per_sec": 5242880,
        "read_ops_per_sec": 32,
        "write_ops_per_sec": 180
      },
      "voting_file": false,
      "quality": "ok"
    }
  ],
  "next_cursor": null,
  "has_more": false
}
```

Disk paths and failure groups are Admin-only. A disk with an unknown or candidate state is returned with `group_id` null and a capability note rather than being silently dropped.


`GET /api/v1/asm/{target_id}/operations?limit=100`

```json
{
  "target_id": "abcdefabcdefabcdefabcdefabcdefab",
  "sampled_at": "2026-12-01T10:00:05Z",
  "active": true,
  "items": [
    {
      "group_id": "55555555555555555555555555555555",
      "group_name": "DATA",
      "operation": "REBALANCE",
      "state": "RUN",
      "power": 8,
      "actual": 8,
      "sofar": 4200,
      "est_work": 10000,
      "est_rate": 120.5,
      "est_minutes": 48,
      "progress_pct": 42.0,
      "had_error": false,
      "quality": "ok"
    }
  ]
}
```

`est_rate` is expressed in work units per minute as reported by ASM. `progress_pct` is null when `est_work` is zero or negative; it is never invented. A completed or absent operation returns `active: false` with an empty `items` list.

`GET /api/v1/asm/{target_id}/metrics` uses the same history envelope as server metrics. ASM series identify an entity as `asm_disk_group` or `asm_disk` and never include a path, failure group, or client name. Capacity history is keyed by stable inventory identifiers, so renaming a disk group does not split its series.

### 11.7 Pagination, errors, and empty-state rules

- Inventory endpoints use an opaque `cursor` derived from the last stable identifier and sort key. They do not accept offsets.
- History endpoints use `from`, `to`, `interval`, `limit`, `before`, and `before_id`, matching the existing metric-history contract.
- A history request is limited to 24 keys, a 30-day window, and 2000 points per series. Positive-interval downsampling is rejected when the full result would exceed one page.
- Storage and ASM disk lists are limited to 500 rows per page. Operations are limited to 100.
- An unknown server, target, group, or disk returns `404`. A duplicate display name or duplicate machine identity returns `409`. Invalid bounds return `422`. A central database outage returns `503`.
- Probe and target failures are represented as capability states in a successful response. They do not become `500` or expose stderr, SQL text, or driver text.
- Empty is not the same as unavailable. An empty list with an `available` capability means the entity genuinely does not exist. An unavailable capability means the value was not collected and must be rendered as unavailable.
- Error payloads contain a safe `detail` and `request_id` only. Private keys, encrypted values, serial numbers in Viewer responses, file paths in Viewer responses, and raw exception text are never returned.


## 12. Collection scheduling and retention strategy

Server probing must not compete with Oracle collection for threads, database sessions, or deadlines. The existing single active collector remains the lease owner and scheduler. Server work gets its own executor, semaphore, timeout budget, and backoff state. ASM work uses the existing Oracle path but its own run kinds and schedules.

### 12.1 Schedule model

The four-profile contract in section 4.3 is refined here by splitting cheap disk counters from filesystem and topology work. This keeps disk I/O at a useful cadence without running `lsblk` and `statvfs` every minute. If a fixed four-profile probe is preferred, run `storage` at 60 seconds and accept the extra mount and topology cost; the recommended split is cheaper and easier to reason about.

| Profile | Default interval | Allowed range | Main work | Expected duration |
|---|---:|---|---|---:|
| `fast` | 30 s | 10 to 300 s | `/proc/stat`, `/proc/meminfo`, load, uptime, network counters | under 5 s |
| `io` | 60 s | 15 to 600 s | `/proc/diskstats`, sysfs queue state, counter deltas | under 10 s |
| `storage` | 300 s | 60 to 3600 s | mountinfo, `statvfs`, inode counts, `lsblk` cross-check | under 30 s |
| `inventory` | 3600 s | 300 to 86400 s | OS, kernel, CPU, device tree, optional LVM and multipath | under 60 s |
| `health` | 3600 s | 600 to 86400 s | SMART and optional NVMe health | under 120 s |

ASM schedules are separate from OS schedules:

| ASM run kind | Default interval | Allowed range | Source | Notes |
|---|---:|---|---|---|
| `capacity` | 300 s | 60 to 3600 s | `V$ASM_DISKGROUP_STAT`, `V$ASM_DISK_STAT` | Routine capacity and I/O counters. |
| `inventory` | 3600 s | 300 to 86400 s | `V$ASM_DISKGROUP`, `V$ASM_DISK`, clients, attributes | Expensive discovery views; do not poll frequently. |
| `operation` | 60 s while active; 300 s idle | 30 to 600 s | `V$ASM_OPERATION` | Low row count; adaptive cadence is preferred. |

A failing `health` profile never delays `fast` or `io`. A failing `storage` profile never blocks Oracle collection. Every schedule row is keyed by owner and profile or target and run kind, so backoff is isolated.


### 12.2 Execution, timeouts, and failure handling

- The existing `CollectorScheduler` remains the only lease owner. Add a second `ThreadPoolExecutor` sized by `server_probe_concurrency` (default 4, range 1 to 16). Oracle collection keeps its current executor and `collector_concurrency` (default 12, range 1 to 16).
- Maintain separate pending maps for `(server_id, profile)` and `(target_id, run_kind)`. A future that belongs to a server probe is never awaited by the Oracle harvest path.
- Dispatch a server profile only when the lease is held, the server is enabled, the profile is due, and no future is pending for that key. This is the duplicate-collection guard in addition to the lease.
- Persist one run row and its samples in one bounded transaction. Cap the batch at 5000 samples. If persistence fails, roll back and write only a failed run row with a safe error category in a second transaction.
- Do not forward-fill missing values. A missing source produces no sample and a capability state. A stale last value is labeled by the read model and is never presented as current.

**Process execution**

- Prefer the system OpenSSH client through `subprocess` with a fixed argument array, `shell=False`, no environment inheritance beyond the allowlist, and a per-probe timeout. OpenSSH is already a mandatory dependency and provides host-key verification, algorithm policy, and `BatchMode`.
- Required client arguments include `-o BatchMode=yes`, `-o StrictHostKeyChecking=yes`, `-o UserKnownHostsFile=<central file>`, `-o IdentitiesOnly=yes`, `-o RequestTTY=no`, `-o ClearAllForwardings=yes`, `-o ControlMaster=no`, `-o ControlPersist=no`, `-o PermitLocalCommand=no`, `-o ProxyCommand=none`, `-o ConnectTimeout=10`, `-o ServerAliveInterval=5`, and `-o ServerAliveCountMax=2`.
- The decrypted private key is written to a `0600` file inside a `0700` runtime directory, used only for that probe, and unlinked in a `finally` block. The key is never placed in an argument, environment variable, log, or error response. If the team requires strictly in-memory key handling, Paramiko is the alternative; it must use a rejecting host-key policy, a pinned key, and an explicit algorithm allowlist.
- Start the probe in its own process group and kill the group on timeout. Drain stdout and stderr with hard caps of 1 MiB and 64 KiB. Never log stderr verbatim.
- Per-profile deadlines are 10 seconds for `fast`, 15 for `io`, 30 for `storage`, 60 for `inventory`, and 120 for `health`, with a hard total cap of 180 seconds.

**Retry and backoff**

- Do not retry immediately within the same interval. A failed probe waits for the next eligible attempt.
- Backoff is exponential with full jitter: base 15 seconds, maximum 900 seconds, reset on a complete success. Keep the existing configurable pattern rather than introducing a second unrelated policy.
- Mark the server `unreachable` after three consecutive transport failures. Keep the last successful samples and capability timestamps; do not delete history.
- A machine-id mismatch sets `identity_mismatch` and blocks collection until an Admin resolves it. A probe version or schema mismatch sets `probe_incompatible`. Neither is retried as a generic transport error.
- A per-capability denial is `partial`, not `failed`. The probe returns the sections it could read, and the collector persists only those sections.
- A timeout or parse failure writes a failed run with a safe category and does not merge partial stdout into a later run.


### 12.3 Retention, clock discipline, and re-registration

| Data | Default retention | Cleanup behavior |
|---|---|---|
| Server metric samples | 90 days | Configurable with `server_metrics_retention_days`; one bounded batch per table per request. |
| ASM metric samples and operation samples | 90 days | Configurable with `asm_metrics_retention_days`; same bounded pattern. |
| Server and ASM collection runs | 30 days after their samples are gone | Only empty runs are eligible; never delete a run with child samples. |
| Inventory | Indefinite | `present = false` preserves identity and history; no automatic purge. |
| Capability state | Current only | Overwritten on each probe; not a time series. |

Cleanup is explicit and Admin-authorized. Proposed routes are `DELETE /api/v1/servers/metrics/expired` and `DELETE /api/v1/asm/metrics/expired`, each returning per-table deleted counts. There is no hidden cleanup scheduler, matching the existing retention design.

**Clock discipline**

- The collector stamps `sampled_at` in naive UTC. The probe reports source wall time and monotonic time; the collector stores the computed skew on the run.
- Rates use monotonic time within one boot id. A boot change invalidates the delta and produces `counter_reset`.
- If absolute skew exceeds a configured threshold, record a `clock_skew` capability or warning. Do not adjust source timestamps.
- Never compare two servers by wall clock and never use local timezone offsets in persistence.

**Re-registration and identity**

- A hostname or address change is a metadata update, not a new server.
- A machine-id change sets `identity_mismatch` and requires an Admin decision. A duplicate machine-id at registration returns `409`.
- Retiring a server is explicit. Histories are retained for the configured period and are not reassigned to another server.
- Key rotation generates a new keypair, installs the new public key through the approved process, activates it, and retires the old key. It does not change the server identifier.
- A server that is disabled stops being scheduled but remains visible with its last state.

**Heartbeat and health**

- Pull collection has no separate heartbeat. `last_contact_at` and `last_success_at` are the liveness signals. A profile is stale after three expected intervals without success.
- If a push agent is selected later, it must send a heartbeat every 30 seconds and be marked offline after three missed intervals. The API and data model must not depend on a heartbeat in phase 1.

**Avoiding over-polling and backpressure**

- Apply jitter of 0 to 10 seconds to server schedules and 0 to 3 seconds to ASM schedules, matching the existing jitter pattern.
- Poll ASM operations every 60 seconds only while an operation is active; return to 300 seconds when idle.
- Compute an inventory revision hash in the probe and skip inventory writes when nothing changed. The probe still runs; only redundant persistence is avoided.
- Skip `health` entirely when SMART is unsupported, and skip `inventory` optional sections when their utilities are absent.
- Use a bounded executor queue. If it is full, do not enqueue unbounded work; leave the profile due and try again on the next poll.
- On shutdown, stop dispatching, wait for the bounded in-flight set, terminate child processes, and release the lease only after the server futures are drained or cancelled.


## 13. Security considerations

The design adds a new remote-execution path and a new class of privileged storage reads. The security goal is to keep the collector compromise from becoming broad root access, keep monitored-host compromise from exposing OraPulse credentials, and keep infrastructure paths out of low-privilege responses and logs.

### 13.1 SSH key and host identity management

- Generate one Ed25519 keypair per server. Never reuse a key across servers and never use a shared automation key.
- Store the public key and fingerprint as normal inventory. Encrypt the private key with Fernet through the existing `core/secrets.py` code path.
- Use a distinct encryption key value for server keys and database passwords, even though the same Fernet implementation is reused. A single leaked key must not unlock both classes of secret. Proposed setting: `ORAPULSE_SERVER_ENCRYPTION_KEY`.
- Require the encryption key whenever any server key exists. Refuse to start the collector or serve server mutations if the key is absent. There is no plaintext fallback.
- Rotate by generating a new keypair, installing the public key through the reviewed process, activating it, and retiring the old key. Replacing the environment variable alone is not rotation.
- Pin the SSH host key during registration. Store the fingerprint and a central `known_hosts` entry. Never run `ssh-keyscan` at collection time and never auto-add an unknown host key.
- Record registration, test, rotation, enable, disable, and deletion as audit events with the acting Admin and server identifier. Never record key material.
- Revocation is immediate on the server side by removing the `authorized_keys` entry or disabling the account. OraPulse must also mark the key retired and stop using it.

### 13.2 Least privilege and helper integrity

- The SSH account is unprivileged by default. The only root path is the exact helper subcommand allowlist for SMART, LVM, and multipath.
- Helper binaries are root-owned, mode `0755`, in a root-owned directory that the probe account cannot write. The deployment should publish a SHA-256 manifest and verify it during rollout.
- The helper accepts no caller path, glob, shell string, or arbitrary option. It enumerates devices itself and uses fixed argument arrays.
- `sudoers` must set `!requiretty`, a fixed `secure_path`, `env_reset`, and `!setenv`. Do not grant a shell, an editor, a package manager, `systemctl`, or `dmsetup` through sudo.
- SELinux or AppArmor policy must allow only the probe and helper paths, the required procfs and sysfs reads, and the fixed utilities. Test the policy in enforcing mode, not permissive mode.
- The probe never runs as the Oracle software owner and never reads Oracle Home, wallets, `orapw` files, or ASM device nodes for the SQL-based design.


### 13.3 Network and credential boundaries

- The collector initiates SSH outbound to the monitored servers. Monitored servers do not open an inbound connection to OraPulse and do not receive central schema credentials.
- Restrict the server-side account with `from=` to the collector source addresses and `AllowUsers` or an equivalent SSH policy. Do not expose the account to the public internet.
- Do not use SSH agent forwarding, port forwarding, reverse tunnels, X11 forwarding, or a TTY. Do not enable `ControlPersist`.
- The API process never opens SSH or Oracle target connections during a request. Only the lease-holding collector probes servers and targets.
- The ASM Mode B credential is separate from every database credential. It uses the same encrypted storage code path, fixed SQL, a read-only transaction, row limits, and call timeouts. It is enabled only by an explicit `ORAPULSE_ALLOW_ASM_PRIVILEGED` setting and a reviewed policy.
- Never use OS authentication, `asmcmd`, `sqlplus`, a local Oracle client, or a shell for ASM. Direct ASM access is SQL over SQL*Net with a privileged account, not an OS trust relationship.
- Reject ASM Mode B when the encrypted key is missing, when the target is not explicitly marked as an ASM target, or when the environment policy disables privileged targets.

### 13.4 Data sensitivity and redaction

- Hostnames, addresses, account names, mount points, device paths, serial numbers, WWNs, ASM paths, failure groups, and client names are infrastructure-sensitive. Return them only to Admin by default.
- Viewer time-series responses use opaque entity identifiers and numeric values. They do not contain paths, serials, mount options, failure groups, or SQL text.
- Logs contain event names, server and target identifiers, profile, duration, counts, and safe error categories. They never contain private keys, ciphertext, passwords, raw stderr, raw Oracle errors, SQL text, bind values, serial numbers, or device paths.
- The probe never emits environment variables, command lines, file contents, package lists, process lists, or arbitrary text. Text fields are printable, stripped, and length-bounded.
- Error responses are generic and include a request identifier. Validation errors for secret-named fields return `Invalid value`, matching the existing API behavior.
- Do not store raw SMART output, raw LVM JSON, or raw multipath JSON. Store only the fixed fields needed by the catalog and a capability result.

### 13.5 Fixed SQL and read-only target behavior

- Every ASM and Oracle storage-path statement is fixed in `oracle/`. No user input becomes SQL. Only the row limit is bound.
- Run target statements inside a read-only transaction, with the existing call timeout, pool, and safe error classification.
- Do not add endpoints for arbitrary SQL, DDL, DML, grants, session kills, or target configuration changes.
- A missing grant or missing view is `insufficient_privileges` or `view_unavailable`. It never triggers an automatic grant, a broader role, or a fallback to `SYS`.
- Do not use AWR, ASH, `DBA_HIST_*`, Diagnostics Pack, or Tuning Pack for this feature.

### 13.6 Audit and incident response

- Audit server registration, key rotation, connection tests, enable and disable actions, ASM privileged-mode enablement, and retention cleanup. Record the actor, time, server or target identifier, and outcome.
- On suspected collector compromise: revoke server keys, disable the server records, remove the public keys from monitored hosts, rotate the encryption key, and review SSH and sudo logs. Do not silently delete history.
- On suspected monitored-host compromise: disable the server, rotate its key, review the probe and helper installation, and verify host-key and binary hashes.
- On suspected ASM credential exposure: disable the ASM target, rotate the credential, review grants and audit logs, and confirm that no raw path or SQL text reached logs or responses.
- Never claim an incident is resolved by deleting a log line. Preserve evidence and follow the existing secret-exposure process.


## 14. Implementation phases

The phases are ordered so each one produces a reviewable increment without changing existing Oracle collection behavior. Phase 1 and phase 5 can overlap after the data model review, but phase 2 must land before any server collection is enabled.

| Phase | Scope | Main deliverables | Exit criteria | Relative size |
|---|---|---|---|---|
| 0 | Validation and sign-off | Lab hosts for at least RHEL or Oracle Linux, Ubuntu or Debian, and SUSE; one ASM test database; evidence for procfs and sysfs access, helper behavior, SSH forced command, and ASM grants | Every assumption marked unverified has a recorded result or an explicit deferral; security review approves the account and helper model | Small |
| 1 | Data model and contracts | `models/server.py`, `models/asm.py`, schemas, repositories, migration `0006_server_monitoring`, model tests, Oracle DDL compile tests | Empty tables migrate in a test environment; no existing table or constraint changes; cascade and timestamp assertions pass | Medium |
| 2 | Server registration and fast metrics | Admin server API, key generation and encryption, host-key pinning, test connection, scheduler executor, `fast` profile, capabilities, CPU and memory history API | One server collects for 24 hours; a forced failure does not affect Oracle collection; duplicate registration and machine-id mismatch return safe errors | Medium |
| 3 | Storage inventory, filesystem, and I/O | `io` and `storage` profiles, mount and device upsert, `statvfs`, diskstats deltas, topology and filesystem APIs, layered graph tests | Capacity is never double-counted; inaccessible mounts are explicit; reboot produces `counter_reset`, not spikes | Large |
| 4 | Optional privileged storage helpers | Root-owned helper, narrow sudoers, SMART, LVM, multipath, capability states, security review | A denied helper yields `permission_denied`; no broad sudo; helper cannot be used for arbitrary paths or commands | Medium |
| 5 | ASM Mode A | Migration `0007_asm_storage`, least-privilege grants, fixed SQL, capacity and inventory runs, operation and client collection, ASM APIs | Disk groups, disks, usable-file headroom, offline disks, and operations are correct on the test database; missing grants and absent ASM are explicit | Large |
| 6 | Optional ASM Mode B | Dedicated ASM target, `sysasm` or equivalent policy, explicit privileged setting, separate credential | Security review approves the exception; the credential is isolated and rotation is tested | Medium |
| 7 | Frontend and alerts | Server list and detail pages, storage graph, filesystem and I/O charts, ASM pages, overview counts, role-gated navigation | Admin and Viewer paths are tested; paths and serials never appear in Viewer responses; visual review passes | Large |
| 8 | Hardening and scale | 64-server load test, SSH concurrency and jitter tuning, timeout and backpressure evidence, agent decision memo | Collection remains within deadlines; no unbounded queue; scale limits and the next architecture step are documented | Medium |

Phase 1 must not alter `op_metric_samples`, `op_collection_runs`, `op_collection_schedules`, or their check constraints. Phase 5 uses the existing target registry but its own ASM run and schedule tables. Phase 7 must consume only the APIs defined here and must not read SSH or Oracle directly.

Every phase follows the repository change workflow: model first, generated migration review, Oracle DDL review, tests, then an authorized environment check. No phase in this document authorizes a migration, a package installation, an OS account, or a server configuration change.


## 15. Risks, limitations, and unresolved questions

### 15.1 Verified against the current repository

- OraPulse is a synchronous FastAPI and SQLAlchemy application with a separate lease-held collector. The central schema is Oracle, with 32-character hexadecimal identifiers and plain `TIMESTAMP` columns.
- Existing target credentials use Fernet encryption through `core/secrets.py`. The API and collector fail closed when the key is missing.
- Existing roles are Admin and Viewer. Target configuration is Admin-only, and Viewer reads bounded history. Fixed target SQL is isolated in `oracle/`.
- Existing defaults are 15 to 300 seconds for Oracle groups, 15 to 900 seconds for failure backoff, 12 collector workers, a 60-second lease, and a 90-day metric retention default.
- The repository reference documents detailed `V$ASM_DISK` and `V$ASM_DISKGROUP` columns. It does not document the full column list for `V$ASM_OPERATION`, `V$ASM_CLIENT`, `V$ASM_ATTRIBUTE`, or `V$ASM_DISK_IOSTAT`.
- The existing history service supports bounded windows, cursor pagination, positive-interval downsampling, and one-batch retention. The server design reuses those patterns rather than inventing a second API style.

### 15.2 Not verified in this environment

- Exact ASM view columns, row visibility from a database instance, and PDB behavior for each Oracle release.
- Whether a least-privilege non-`SYSASM` account can query every required ASM view on every supported ASM release.
- Whether `V$ASM_DISK_STAT` exposes all I/O counters on every release, or whether `V$ASM_DISK_IOSTAT` is required.
- Whether `USABLE_FILE_MB` and `REQUIRED_MIRROR_FREE_MB` are present and signed on every target release.
- SMART access and JSON support for each device transport, controller, virtual disk, and cloud volume.
- LVM and multipath JSON output and privilege behavior on each distribution and version.
- `lsblk --json`, `smartctl --json`, and OpenSSH `restrict` availability on older RHEL, Oracle Linux, and SUSE releases.
- SELinux and AppArmor policy behavior for the probe and helpers.
- Python 3 availability on minimal or older images, and the operational cost of the binary-probe fallback.
- Ubuntu, Debian, and SUSE package names and service behavior on the target fleet.
- Any frontend chart, navigation, or visual design. This document defines APIs and data, not a completed UI.

### 15.3 Risk register

| Risk | Impact | Mitigation | Residual risk |
|---|---|---|---|
| Collector or SSH key compromise | Access to many servers and optional root helpers | Per-server keys, Fernet at rest, forced command, source restriction, no forwarding, rotation, audit | A compromised collector can still probe every enabled server until keys are revoked. |
| Helper escape or argument injection | Root on a monitored host | Root-owned fixed helper, no caller paths, exact sudoers commands, no shell, security review | A bug in the helper remains a root path on that host. |
| ASM Mode B credential exposure | Broad ASM control | Separate credential, explicit setting, read-only SQL, fixed statements, rotation, audit | ASM privileged accounts are inherently high impact. |
| Incorrect storage accounting | Misleading capacity and alerts | Layered graph, no cross-layer sums, bind-mount deduplication, explicit tests | Unusual storage stacks can still require manual mapping. |
| Missing ASM or SMART data | Blank or incomplete UI | Explicit capability states, no zero fill, optional Mode B, clear labels | Some environments will never expose the data. |
| SSH latency or connection storms | Delayed server metrics | Separate executor, bounded concurrency, jitter, timeouts, backpressure | Very large fleets need the agent option. |
| Clock skew or reboot | Wrong rates and spikes | Monotonic deltas, boot id, `counter_reset`, skew warning | Bad NTP still affects display timestamps. |
| Cloned host identity | Duplicate or merged histories | Hashed machine id, duplicate rejection, Admin confirmation, no auto-merge | Manual cleanup is required after cloning. |
| Migration size and DDL cost | Slow or failed deployment | Two reviewable migrations, no partitioning first, Oracle compile tests, authorized rollout | Large schemas still need a maintenance window. |
| History growth | Central schema pressure | 90-day defaults, indexed retention, bounded batches | Very large fleets need rollups or partitioning. |
| Secret leakage in logs or responses | Credential or topology exposure | Redaction, safe categories, role gating, secret scans | Human error remains possible; scans are required. |
| Probe package tampering | False or malicious output | Root-owned files, checksum manifest, restricted directories, host monitoring | Host compromise can defeat any local control. |


### 15.4 Open questions for review

1. Which ASM views and columns are actually available on the supported Oracle releases, and are they populated for a PDB session?
2. Is a non-`SYSASM` least-privilege account sufficient for every required ASM view, or must Mode B remain privileged?
3. Does `V$ASM_DISK_STAT` provide the required I/O counters on every target, or is `V$ASM_DISK_IOSTAT` the only source?
4. Are `USABLE_FILE_MB` and `REQUIRED_MIRROR_FREE_MB` present and signed on every supported release?
5. Which SMART transports, RAID controllers, and cloud volumes must be supported, and which are explicitly unsupported?
6. Which LVM and multipath versions must the helper support, and what is the minimum JSON output version?
7. Is Python 3 guaranteed on every monitored host, or is a static binary probe required for older images?
8. Should the collector use the system OpenSSH client with a short-lived key file, or Paramiko with in-memory key handling?
9. How should cloned virtual machines and shared container machine ids be handled operationally?
10. Are 90-day server and ASM retention and the proposed intervals acceptable, or should they differ by environment?
11. Is RAC in scope for the next phase, and how should `GV$ASM_*` rows be deduplicated across nodes?
12. Should server and storage alerts use the existing alert rules immediately, or wait for a separate threshold design?
13. Is Windows or WSL monitoring required, and if so, which separate probe and privilege model applies?
14. Who owns the frontend information architecture for the layered storage graph?

### 15.5 Assumptions

- The collector host has an OpenSSH client and outbound network access to monitored servers and Oracle listeners.
- Monitored servers are Linux. Windows is out of scope for this phase.
- The central schema remains Oracle 19c-compatible and does not require native `BOOLEAN`, `TIMESTAMP WITH TIME ZONE`, or a new database feature.
- A single collector lease owns scheduling. Multi-region or active-active collectors are not part of this design.
- Administrators can install the probe and optional helpers through a reviewed process. OraPulse does not install packages, create accounts, or change server configuration.
- The existing target registry can represent a database target and an optional dedicated ASM target without a schema rewrite.
- Admin users are trusted with infrastructure paths and device metadata. Viewer users are not.

### 15.6 What this document did not do

- No application source file was modified.
- No database migration was created or applied.
- No package was installed.
- No server configuration was changed.
- No operating-system account was created.
- No SSH or Oracle probe was executed against a monitored server for this design.
- No claim is made that an unverified view, privilege, utility, or distribution behavior works. Each item is marked for validation before implementation.

The next step is a design review with the validation evidence from phase 0. Implementation should not begin until the account, helper, ASM grant, and transport decisions are approved.

