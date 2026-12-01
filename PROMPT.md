# OraPulse — Server-Side Monitoring & ASM Storage Architecture

## Objective

Extend OraPulse beyond Oracle database monitoring to also capture server-side metrics, with particular emphasis on storage monitoring.

The application should eventually provide visibility into both:

1. **Operating System / Server Metrics**
   - CPU and memory utilization
   - Physical and logical storage
   - Filesystems and mount points
   - Disk capacity and utilization
   - Disk I/O performance
   - Network statistics
   - Server health and uptime

2. **Oracle ASM Storage Metrics**
   - ASM disk groups
   - Total, usable, and free capacity
   - Used space and utilization percentage
   - ASM disks and their states
   - Redundancy configuration
   - Disk group health
   - Storage imbalance and rebalance operations

The immediate task is to investigate the existing project and produce a technical architecture and implementation plan. **Do not implement anything yet.**

---

## Phase 1 — Understand the Existing Project

Before making any recommendations, thoroughly inspect the project.

Start by reading:

- `ai-docs/`
- `docs/`

Read the relevant documentation in full, including architecture descriptions, development guidelines, database schemas, technical decisions, and implementation notes.

Do not assume that the documentation is complete or up to date. Verify important details against the actual source code.

Pay particular attention to:

### Backend
- Application architecture and module organization.
- Oracle database connection management.
- SQLAlchemy models and database access patterns.
- Alembic migrations.
- Existing metric collection mechanisms.
- Metric scheduling and collection intervals.
- Historical metric storage.
- Error handling, retries, and connection failures.
- Configuration management.
- API endpoint organization.

### Oracle Monitoring
- Existing Oracle metric collectors.
- SQL queries used to retrieve database metrics.
- Oracle dynamic performance views (`V$`, `GV$`, `CDB_`, etc.).
- Existing monitoring targets and their configurations.
- How metrics are normalized, stored, and exposed through APIs.

### Frontend
- Dashboard architecture.
- Existing monitoring pages and charts.
- ECharts configuration and conventions.
- API integration patterns.
- Target selection and filtering.
- Historical data visualization.

### Existing Infrastructure
- How OraPulse connects to multiple Oracle databases.
- Whether monitoring targets represent individual database instances, servers, or both.
- How connections and credentials are managed.
- Whether the application already has any concept of a host or server associated with a database.

Produce a concise summary of the existing architecture before proceeding.

Do not redesign existing components unnecessarily.

---

## Phase 2 — Design the Server Monitoring Architecture

Design a server-side monitoring subsystem that integrates cleanly with OraPulse.

Consider the following collection approaches:

1. SSH-based remote collection.
2. A lightweight Python agent installed on monitored servers.
3. A local collector running on the monitored server.
4. Existing operating-system interfaces and utilities.
5. Oracle-native interfaces where appropriate.

Evaluate each approach based on:

- Security.
- Required privileges.
- Installation complexity.
- Network requirements.
- Reliability.
- Collection overhead.
- Linux distribution compatibility.
- Windows compatibility, if relevant.
- Long-term maintainability.
- Ease of monitoring multiple servers.

Do not automatically choose SSH or an agent without comparing the alternatives.

The architecture should support multiple monitored servers, potentially hosting multiple Oracle databases.

A server should be an independent monitoring target, not merely an attribute of a database connection.

Explain how the relationship between these entities should work:

- Monitoring Target
- Server / Host
- Oracle Database
- Oracle Instance
- ASM Instance
- ASM Disk Group

Avoid unnecessary duplication when multiple databases share the same server.

---

## Phase 3 — Define the Metrics

Create a detailed metric catalog.

For every metric, document:

- Metric name.
- Description.
- Unit.
- Collection source.
- Collection method.
- Required privileges.
- Suggested collection interval.
- Whether it should be stored historically.
- Whether it is a gauge, counter, or derived metric.

### A. CPU

Consider:

- Overall CPU utilization.
- User, system, idle, and I/O wait percentages.
- Load average.
- CPU core count.
- Per-core utilization, if practical.
- Context switches.
- CPU steal time, where available.

### B. Memory

Consider:

- Total physical memory.
- Available memory.
- Used memory.
- Memory utilization.
- Swap total, used, and free.
- Swap activity.
- Page faults.
- Cached and buffered memory.

Clearly distinguish between memory used by applications and memory used by the operating system for caching.

### C. Storage and Filesystems — High Priority

This is the most important part of the project.

Consider:

- Physical disks and logical devices.
- Disk capacity.
- Disk usage.
- Free and available space.
- Filesystem type.
- Mount points.
- Filesystem utilization percentage.
- Inode utilization.
- Read and write throughput.
- Read and write IOPS.
- Read and write latency.
- Disk queue length.
- Device utilization.
- Disk health, where available.
- LVM volumes and logical volumes.
- Multipath devices, where applicable.

Pay special attention to Oracle-related storage:

- Oracle datafile locations.
- Redo log locations.
- Archive log locations.
- FRA locations.
- Oracle software and diagnostic directories.
- ASM devices and their underlying storage devices.

Determine which of these can be discovered automatically and which require additional configuration or permissions.

Avoid double-counting storage when logical volumes, partitions, physical devices, and multipath devices represent different layers of the same storage.

### D. Network

Consider:

- Network interfaces.
- Interface state.
- Received and transmitted bytes.
- Received and transmitted packets.
- Bandwidth utilization.
- Packet errors and drops.
- Network throughput.

### E. System Information

Consider:

- Hostname.
- Operating system and version.
- Kernel version.
- Architecture.
- Uptime.
- Boot time.
- Number of CPU cores.
- Total physical memory.
- Server time and timezone.

---

## Phase 4 — ASM Storage Monitoring — High Priority

The current OraPulse application does not display ASM storage information. Investigate how to add this capability independently of OS-level storage monitoring.

Identify the appropriate Oracle views and collection queries.

Investigate at least:

- `V$ASM_DISKGROUP`
- `V$ASM_DISKGROUP_STAT`
- `V$ASM_DISK`
- `V$ASM_OPERATION`
- `V$ASM_CLIENT`
- `V$ASM_ATTRIBUTE`

Also investigate their `GV$` equivalents where relevant.

Design metrics for:

### Disk Groups
- Disk group name.
- State and type.
- Redundancy.
- Total capacity.
- Free capacity.
- Used capacity.
- Usable file space.
- Required mirror free space.
- Percentage utilization.
- Offline disks.
- Compatibility attributes.

Be precise about the difference between `FREE_MB`, `USABLE_FILE_MB`, and total capacity. Do not treat them as interchangeable.

### ASM Disks
- Disk name.
- Disk path.
- Disk group.
- Total capacity.
- Free capacity.
- Disk state.
- Mount status.
- Header status.
- Failure group.
- Read and write statistics, where available.

### ASM Operations
- Rebalance operations.
- Operation state.
- Power.
- Estimated work.
- Completed work.
- Estimated time remaining.

### Important ASM Considerations

Investigate how OraPulse can access ASM information when:

- The monitored database uses ASM.
- The ASM instance runs separately from the database instance.
- The database and ASM run on the same server.
- The database and ASM have different Oracle homes.
- RAC is involved.
- The monitoring account connects to a database rather than directly to the ASM instance.

Determine whether connecting directly to the ASM instance is necessary or whether the required information can be retrieved through the database instance.

Document the necessary privileges and limitations of each approach.

---

## Phase 5 — OS User and Privilege Requirements

This is a critical deliverable.

I need a precise recommendation for which operating-system account OraPulse should use to collect server metrics.

Evaluate the following approaches:

1. A dedicated, unprivileged Linux account.
2. A dedicated account with narrowly scoped sudo permissions.
3. An account belonging to existing Oracle-related groups.
4. Running a lightweight monitoring agent under a dedicated service account.
5. Running collectors as the Oracle software owner.

For each approach, explain:

- Which metrics it can collect.
- Which commands and files it needs to access.
- Which groups it should belong to.
- Whether sudo is required.
- Whether root access is necessary.
- Security implications.
- Operational disadvantages.

### Required distinction

Do not simply recommend running the monitoring process as root.

Prefer the principle of least privilege.

Identify which metrics are available to an ordinary Linux user through `/proc`, `/sys`, and standard utilities, and which require elevated privileges.

Investigate access requirements for:

- `/proc/stat`
- `/proc/meminfo`
- `/proc/diskstats`
- `/proc/mounts`
- `/proc/uptime`
- `/sys/block/`
- `df`
- `lsblk`
- `iostat`
- `smartctl`
- LVM utilities
- Multipath utilities
- Oracle ASM views and connections

Determine which tools are optional dependencies rather than mandatory requirements.

### Deliverable: Permission Matrix

Create a table similar to:

| Metric category | Required account | Required groups | sudo | Root required |
|---|---|---|---|---|
| CPU | TBD | TBD | TBD | TBD |
| Memory | TBD | TBD | TBD | TBD |
| Filesystem capacity | TBD | TBD | TBD | TBD |
| Disk I/O | TBD | TBD | TBD | TBD |
| SMART health | TBD | TBD | TBD | TBD |
| LVM | TBD | TBD | TBD | TBD |
| ASM | TBD | TBD | TBD | TBD |
| Network | TBD | TBD | TBD | TBD |

Do not fill this table with assumptions. Research and verify the actual requirements.

If certain operations require root, explain why and investigate whether a restricted helper or narrowly scoped sudo rule can provide the same functionality.

Also recommend how credentials should be stored, rotated, and used securely by OraPulse.

---

## Phase 6 — Data Model and API Design

Based on the existing OraPulse architecture, propose the necessary database models and API changes.

Consider separate entities for:

- Servers.
- Server interfaces.
- Storage devices.
- Filesystems and mount points.
- Server metrics.
- ASM disk groups.
- ASM disks.
- ASM operations.

Avoid storing unnecessary static metadata repeatedly in historical metric records.

Distinguish between:

- Current inventory and configuration.
- Historical time-series metrics.
- Derived metrics.

Recommend appropriate collection timestamps, unique identifiers, indexes, retention policies, and aggregation strategies.

Follow the project's existing SQLAlchemy and Alembic conventions.

Prefer plain `TIMESTAMP` columns, consistent with the existing project conventions.

For APIs, propose endpoints for:

- Server inventory.
- Server details.
- Server metrics.
- Storage inventory.
- Filesystem utilization.
- Disk I/O metrics.
- ASM disk groups.
- ASM disks.
- ASM operations.

Show representative response schemas, not just endpoint names.

---

## Phase 7 — Collection and Scheduling Design

Explain how server metrics should be collected without interfering with existing Oracle metric collection.

Consider:

- Independent collection schedules.
- Configurable collection intervals.
- Asynchronous collection.
- Timeouts.
- Retries.
- Missing metrics.
- Unreachable servers.
- Duplicate collection prevention.
- Agent heartbeat, if an agent is selected.
- Historical data retention.
- Clock synchronization.
- Server identity and re-registration.

Avoid excessive polling and unnecessary database writes.

Recommend sensible default intervals for different metric categories.

---

## Phase 8 — Final Deliverables

Create a technical design document under `ai-docs/`, following the project's existing documentation conventions.

The document must contain:

1. Existing OraPulse architecture summary.
2. Recommended server monitoring architecture.
3. Architecture alternatives and trade-offs.
4. Server and storage metric catalog.
5. ASM monitoring design.
6. OS user and privilege requirements.
7. Detailed permission matrix.
8. Required Linux packages and dependencies.
9. Database model proposals.
10. API design and response examples.
11. Collection scheduling and retention strategy.
12. Security considerations.
13. Implementation phases.
14. Risks, limitations, and unresolved questions.

Also provide:

- A recommended deployment model.
- The exact OS account configuration you recommend.
- The minimum required privileges.
- Any optional privileges needed for advanced storage monitoring.
- Example Linux commands for creating the dedicated account and configuring its permissions, but do not execute them.
- A clear separation between mandatory and optional dependencies.

## Final Instructions

- Do not modify application source code.
- Do not execute database migrations.
- Do not install packages.
- Do not modify server configurations.
- Do not create OS accounts or change permissions.
- Do not assume all monitored servers use the same Linux distribution.
- Do not assume ASM is installed on every database server.
- Verify recommendations against the actual OraPulse codebase and relevant Oracle/Linux documentation.
- Explicitly identify any assumptions or information that cannot be verified.

The goal is to produce an implementation-ready architecture that can be reviewed before any development begins.

Prioritize security, accurate storage accounting, low collection overhead, and compatibility with OraPulse's existing architecture.