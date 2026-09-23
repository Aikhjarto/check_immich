# check_immich

A Nagios/Icinga plugin for [Immich](https://immich.app/), written in Python 3
with the standard library only. It talks to the Immich REST API, so the
monitoring host needs nothing but network access and an API token.

| Mode | Answers |
|---|---|
| `health` | Does the server answer its ping endpoint, and how fast? |
| `storage` | How much of the storage is used? |
| `stats` | How many photos and videos are stored, and how much space do they use? |

## Usage

```sh
check_immich health  -H immich.example.com
check_immich storage -H immich.example.com -f /etc/icinga2/immich.token -w 80 -c 90
check_immich stats   -H immich.example.com -f /etc/icinga2/immich.token
```

Common options: `-H` host name (required), `-p` port (default 2283), `-S` for
HTTPS, `-k` to skip certificate verification, `-t` timeout in seconds.

## API token

`health` uses the unauthenticated ping endpoint. `storage` and `stats` need an
API token, created in Immich under **Account settings → API keys**. Read
permissions are enough.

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

## Thresholds

`-w` and `-c` take a range as defined by the
[monitoring plugins guidelines](https://www.monitoring-plugins.org/doc/guidelines.html#THRESHOLDFORMAT):
`10` alerts outside 0..10, `10:` below 10, `~:10` above 10, `10:20` outside
10..20, and `@10:20` inside 10..20.

The thresholds apply to the response time in seconds (`health`), the storage
usage in percent (`storage`) and the used space in bytes (`stats`). Byte
thresholds accept the suffixes `K`, `M`, `G`, `T` and `P`, for example
`-w 500G -c 1T`.

## Performance data

```
IMMICH STORAGE OK - 14.23% of the storage used (42.0 GiB of 295.2 GiB, 238.2 GiB available) | usage=14.23%;80;90;0;100 used=45109366784B;;;0;316949987328 available=255717974016B;;;0;316949987328
```

## Exit codes

`0` OK, `1` WARNING, `2` CRITICAL, `3` UNKNOWN. An unreachable server is
CRITICAL; a rejected token, a missing token or an unparsable answer is UNKNOWN.
