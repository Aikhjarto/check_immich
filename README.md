# check_immich

A Nagios/Icinga plugin for [Immich](https://immich.app/), written in Python 3
with the standard library only. It talks to the Immich REST API, so the
monitoring host needs nothing but network access and an API token.

| Mode | Answers |
|---|---|
| `health` | Does the server answer its ping endpoint, and how fast? |
| `jobs` | Does a job run for too long, is a queue paused, do failed jobs pile up? |
| `libraries` | Have external libraries gone offline, and when were they last scanned? |
| `storage` | How much of the storage is used? |
| `stats` | How many photos and videos are stored, and how much space do they use? |
| `update` | Is a newer Immich release available than the one that is running? |

`rotate` is not a check: it gives the API key a new secret, see
[Key rotation](#key-rotation).

## Usage

```sh
check_immich health  -H immich.example.com
check_immich storage -H immich.example.com -f /etc/icinga2/immich.token -w 80 -c 90
check_immich stats   -H immich.example.com -f /etc/icinga2/immich.token
check_immich update  -H immich.example.com -f /etc/icinga2/immich.token
check_immich jobs    -H immich.example.com -f /etc/icinga2/immich.token -w 2h -c 6h
check_immich libraries -H immich.example.com -f /etc/icinga2/immich.token
```

Common options: `-H` host name (required), `-p` port (default 2283), `-S` for
HTTPS, `-k` to skip certificate verification, `-t` timeout in seconds.

## API token

`health` uses the unauthenticated ping endpoint. The other checks need an API
token, created in Immich under **Account settings → API keys**. Read
permissions are enough for the checks (`jobs` needs `queue.read` and
`queueJob.read`, `libraries` needs `library.read`, `library.statistics` and
`asset.read`); `rotate` also needs `apiKey.read` and `apiKey.rotate`.

Never pass the token with `-T` in a service definition: command lines are
visible to every user via `ps`. Put it in a file that only the monitoring user
can read:

```sh
umask 077
printf '%s' 'your-api-token' > /etc/icinga2/immich.token
chown root:nagios /etc/icinga2/immich.token
chmod 0640 /etc/icinga2/immich.token
```

The token is taken from, in this order:

1. `-T` / `--token` (discouraged, see above)
2. `-f` / `--token-file`
3. `$IMMICH_API_TOKEN_FILE`
4. `$IMMICH_API_TOKEN`

## Key rotation

`check_immich rotate` gives the API key a new secret and writes it back into
the token file:

```sh
check_immich rotate -H immich.example.com -f /etc/icinga2/immich.token
```

Immich API keys do not expire, so every run rotates and the cron schedule
decides how often. Rotation keeps the name and the permissions of the key.

Run it from cron as the owner of the token file or as root, not as a check of
the monitoring system, for example weekly:

```
# /etc/cron.d/check_immich-rotate
17 3 * * 0 root chronic /usr/lib/nagios/plugins/check_immich rotate -H immich.example.com -f /etc/icinga2/immich.token
```

`chronic` from moreutils keeps cron quiet unless a run fails. If a rotation
leaves a broken key behind, the `storage` and `stats` checks report it as
UNKNOWN.

How the rotation stays safe:

- A lock file next to the credential (`<file>.lock`) makes sure only one
  rotation runs at a time. The directory has to be writable for it and for the
  replacement file.
- The replacement file is created with the owner and mode of the old one
  before anything is sent to the server, then written, synced and renamed over
  the old file. Checks read either the old or the new key, never a
  half-written one; a check that read the old one just before the switch may
  report UNKNOWN once.
- A failed rotation is never retried. When it is unclear whether the server
  rotated (timeout, server error), `rotate` exits CRITICAL and leaves the file
  alone; the next run shows whether the stored key still works.
- Use a separate key per monitoring host. Copies of the same file on two
  hosts break as soon as one of them rotates.

`rotate` exits `0` when it rotated, `2` when the outcome is uncertain or the
new key does not work, and `3` when nothing was rotated (rejected key, missing
permission, unwritable directory, another rotation running).

## Thresholds

`-w` and `-c` take a range as defined by the
[monitoring plugins guidelines](https://www.monitoring-plugins.org/doc/guidelines.html#THRESHOLDFORMAT):
`10` alerts outside 0..10, `10:` below 10, `'~:10'` above 10, `10:20` outside
10..20, and `@10:20` inside 10..20.

Quote a range with `~` on the command line, as shown: bash expands an
unquoted `~:10` to your home directory followed by `:10`.

The thresholds apply to the response time in seconds (`health`), the storage
usage in percent (`storage`), the used space in bytes (`stats`), the run
time of the longest running job (`jobs`, see [Jobs](#jobs)) and the offline
assets of a library (`libraries`, see [Libraries](#libraries)). Byte
thresholds accept the suffixes `K`, `M`, `G`, `T` and `P`, for example
`-w 500G -c 1T`.

`update` compares the running version (`/api/server/version`) with the latest
release the server itself knows (`/api/server/version-check`, which Immich
fills from GitHub), so the monitoring host needs no internet access. It is
WARNING while a newer release exists, and UNKNOWN if the server's own release
check is more than three days old. It has no thresholds (`-w` and `-c` are
accepted and ignored) and no performance data. A check interval of a few hours
is enough, for example `check_interval 360`.

## Jobs

`jobs` reads the job queues (`/api/queues`) and reports:

- **Jobs that run too long**: WARNING after 2 hours and CRITICAL after 6 hours,
  or after `-w` and `-c`. Durations take the suffixes `s`, `m`, `h` and `d`
  (seconds without a suffix), for example `-w 90m -c 4h`. The message names
  the queue, the job and the id it works on (usually an asset), for example
  `thumbnailGeneration: AssetGenerateThumbnails (id 87dd47ae-…) running for at
  least 1 h 05 min`. `-x QUEUE` leaves a queue out of this check (repeatable),
  for jobs that may legitimately run for hours; a queue name the server does
  not know is UNKNOWN, so a typo does not go unnoticed.
- **Paused queues**: always WARNING, so that a queue paused by hand is not
  forgotten.
- **Failed jobs**: Immich keeps failed jobs in the queue; with
  `--max-failed N` more than N of them are a WARNING. Not checked by default.
  Most errors of the job handlers (a broken image that gets no thumbnail) do
  not count as failed jobs; crashes and jobs that stalled do.

The API tells when a job was created, not when it started, and a job may wait
for hours behind a large import. So the run time counts from the first check
that saw the job running, remembered in a state file
(`$XDG_STATE_HOME/check_immich/jobs-HOST-PORT.json`, or
`~/.local/state/...`; change it with `--state-file`). A job is therefore
noticed at most one check interval late, and a job that was already running
when the check was set up counts from then. If the state file cannot be
written, the check says so in its output and every job counts as just started.

The output lists the queues that hold jobs, one per line, after the summary.
Performance data: the number of active, waiting, delayed and failed jobs, the
number of paused queues and the run time of the longest running job in seconds.

## Libraries

`libraries` looks at the external libraries (`/api/libraries`). An external
library whose import path is gone, for example because a network mount
failed, loses all its assets at the next scan: Immich marks them offline and
moves them to the trash, and emptying the trash later deletes them with their
albums, faces and descriptions. The check counts the offline assets of each
library, trashed ones included (`/api/search/metadata` with the search
filter and cursor paging, Immich 3.2 or later), and is WARNING above
10 and CRITICAL above 100, or above `-w` and `-c`. A few offline assets are
normal: files deleted at the source, or excluded by a new exclusion pattern,
stay offline in the trash until it is emptied. Counting stops at 10,000
("at least 10000").

It is also WARNING if a library was last scanned more than 26 hours ago
(`--max-scan-age`, with the suffixes `s`, `m`, `h` and `d`), or never: the
nightly scan stopped.

Performance data per library, named after it in lower case
(`Fotos Thomas` → `fotos_thomas_…`): the number of assets, the offline assets
and the age of the last scan in seconds.

## Performance data

```
IMMICH STORAGE OK - 14.23% of the storage used (42.0 GiB of 295.2 GiB, 238.2 GiB available) | usage=14.23%;80;90;0;100 used=45109366784B;;;0;316949987328 available=255717974016B;;;0;316949987328
```

## Exit codes

`0` OK, `1` WARNING, `2` CRITICAL, `3` UNKNOWN. An unreachable server is
CRITICAL; a rejected token, a missing token or an unparsable answer is UNKNOWN.
So is a wrong command line, which argparse alone would report with exit code 2,
i.e. CRITICAL.

## Bash completion

`completions/check_immich` completes the modes, the options of each mode and
their values, also when the plugin is called by its full path. The packages
install it; otherwise copy it to bash-completion's directory:

```sh
install -D -m 0644 completions/check_immich /usr/share/bash-completion/completions/check_immich
```

## Tests

```sh
python3 -m unittest -v
```
