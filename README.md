# Oxia client for Blood

A small synchronous, key-value client and JSON command line for [Oxia's public gRPC API](https://oxia-db.github.io/docs/reference/grpc). The runtime uses [Blood 0.0.24](https://github.com/anomalyco/blood/releases/tag/v0.0.24) with the official Blood `grpc` and `proto` packages pinned in [package.lock](package.lock). It speaks HTTP/2 directly. The Go executable and Python are only needed for the integration tests.

## Build and test

Install Blood 0.0.24 and a native compiler toolchain. Run the following commands in a terminal. The first build fetches and verifies the locked Blood packages, runs checks and unit tests, and builds the CLI.

```sh
git clone https://github.com/aahmed-se/oxia-blood.git
cd oxia-blood
./build.sh
./oxia-blood --help
```

To test against [Oxia](https://github.com/oxia-db/oxia), point `OXIA_BIN` at an existing executable or build one using Go 1.26 or later. The suite starts disposable, loopback-only standalone servers with one and four shards and stops them on exit.

```sh
git clone https://github.com/oxia-db/oxia.git ../oxia
git -C ../oxia checkout --detach 9011f11ffee385e6133b43e72ab5f3796768689e
make -C ../oxia build
OXIA_BIN="$PWD/../oxia/bin/oxia" ./build.sh test
```

## Try the CLI

For interactive use, start a development instance in a separate terminal if necessary.

```sh
oxia standalone --public-addr 127.0.0.1:6648 --metrics-addr 127.0.0.1:0
```

Use a disposable namespace for these writes. The commands default to `127.0.0.1:6648` and namespace `default`.

```sh
./oxia-blood routes
./oxia-blood put /demo/name Ada
./oxia-blood get /demo/name
./oxia-blood list /demo/a /demo/z
./oxia-blood ensure /requests/42 hello
./oxia-blood ensure /requests/42 hello
./oxia-blood ensure /requests/42 different  # conflict
```

| Command | Meaning |
| --- | --- |
| `get KEY` | Return version metadata, Base64 and UTF-8 text when valid. |
| `put KEY TEXT` or `put64 KEY BASE64` | Write unconditionally. |
| `create KEY TEXT` | Create only if absent. A duplicate conflicts. |
| `ensure KEY TEXT` | Create an immutable record, or confirm its original bytes and return the existing version. |
| `cas KEY VERSION TEXT` | Replace only if the current version ID matches. |
| `delete KEY [VERSION]` | Delete unconditionally or check the version before deleting. |
| `list START END` | Read each shard over a half-open range. Oxia determines membership using its configured ordering. The client merges results in lexical order. |
| `routes` | Show the shard IDs, advertised leaders and inclusive hash ranges. |

Use the `id` returned by a write, or `version.id` from a read, for a conditional write or delete. Version 0 is valid. Exit codes are 0 for success, 1 for other failures, 2 for an invalid argument, 3 for missing data and 4 for a conflict.

## Use with Millrace

[Millrace](https://github.com/aahmed-se/millrace) uses `get`, `create` and `cas` for cluster placement and checkpoint pointers. Set the following in each coordinator or agent shell, adjusting the binary path if the two projects are in different directories.

```sh
export MILLRACE_OXIA_CLIENT="$PWD/../oxia-blood/oxia-blood"
export OXIA_ADDR=127.0.0.1:6648
export OXIA_NAMESPACE=default
```

## Use the client from Blood

Inside the `oxia_blood` package, the following helper reuses the channel. A root supplies `http.DnsLookup` as in [main.blood](main.blood).

```blood
fn save_request(key: str, payload: [u8]) -> Version
    needs { std.sys.Net, std.sys.Poll, std.sys.Clock, std.sys.Random, http.HostLookup }
    fails { grpc.Status }
{
    let client = Client.open(Config {})?
    defer Client.close(move client)
    client.ensure(key, payload)?
}
```

[client.blood](client.blood) exposes `Client.open`, `close`, `routes`, `get`, `put`, `delete`, `list` and `ensure`. Pass `.None` to `put` for an unconditional write, `.Some(-1)` for create only or `.Some(current.id)` for compare-and-set. The byte API preserves binary data. Each call borrows the client exclusively. Use separate clients for parallel calls.

### A lost acknowledgment

If a request may be retried, use a stable key for that logical request and exactly the same bytes. `ensure` first tries a conditional create. On conflict it reads the stored record. An unmodified record with identical bytes returns its existing version. A different value or a modified record returns a conflict. The client propagates ambiguous transport failures so callers can reconnect and retry deliberately.

This assumes the request key stays immutable and present throughout the retry window. Deleting it permits another create. The guarantee covers that one stored record. Charging a card or updating a second key would need its own atomicity or idempotency design.

## Connection and implementation limits

- Set `OXIA_ADDR=host:port` and `OXIA_NAMESPACE=name` to override the defaults. Use `OXIA_LEADERS=host1:port,host2:port` for additional trusted advertised addresses. The client refuses unlisted destinations. Hostnames and IPv4 are supported.
- This prototype uses plaintext HTTP/2, without authentication or TLS. Use a trusted development network. Each RPC defaults to five seconds. There is no automatic replay of writes.
- The client reads an assignment snapshot on open, then closes that stream. Reopen the client after leader changes or splits. Each write opens a `WriteStream`, waits for one acknowledgment, then closes the request side and checks trailers. Reads use `Read`. List collects the complete key range in memory and does not provide a cross-shard snapshot.
- [wire.blood](wire.blood) implements a subset of [client.proto](https://github.com/oxia-db/oxia/blob/9011f11f/common/proto/client.proto). [routing.blood](routing.blood) implements seed-zero XXH3-64 from the [xxHash specification](https://github.com/Cyan4973/xxHash/blob/dev/doc/xxhash_spec.md) and uses [Oxia's low 32 bits](https://github.com/oxia-db/oxia/blob/9011f11f/common/hash/hash.go). Routing tests cover 31 reference digests. The live suite cross-checks reads and writes with the official CLI.
- Tests used Oxia standalone at commit `9011f11f`. Multiple leaders, failover, sessions, notifications, range scans and administrative APIs are outside the tested client scope.
