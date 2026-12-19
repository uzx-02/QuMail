# Desktop crypto envelope

[Change map](../../../CONTEXT.md) · [Desktop guidance](../../AGENTS.md)

This package turns a draft into protected mail and reconstructs the signed content on receipt.
The inner message preserves authenticated fields so the reader can flag differences in outer headers.

## Send and receive

- [model.py](model.py) defines `Draft`, `Attachment`, `Budget` and `OpenedMessage`.
- In [services.py](services.py), `Compose` prepares outbox work. `MessageBuilder.build` calls `build_inner`, asks the provider to seal the bytes, then calls `build_outer`.
- [provider.py](provider.py) sends operations through `Provider.call` to the [Windows provider](../../native/CONTEXT.md).
- `OpenMessage.open` parses the outer message, inspects the signer, opens the armor and parses the inner message. [mime.py](mime.py) owns `mismatches` and the parsers.

## When changing the format

Trace each writer to its matching parser. Check [mobile readers](../../../QuMail_App/src/bridge/CONTEXT.md) for changes visible on the wire.
A Python draft storage change can affect queued mail without changing the Worker API.

Check [roundtrip](../../tests/test_cryptographic_roundtrip.py), [outbox reconciliation](../../tests/test_outbox_and_reconciliation.py) and [mobile exchange](../../tests/test_mobile_attachment_exchange.py).
