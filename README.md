# vive

Official Python client for the [RoutMe](https://routme.io) WhatsApp messaging API.

RoutMe was formerly called Vive. Package, module and class names keep the `vive` prefix for now.

```bash
pip install vive
```

```python
from vive import Vive

vive = Vive()  # reads VIVE_API_KEY

message = vive.send_text(
    to="15551234567",
    text="Your order shipped.",
    idempotency_key="order-4417-shipped",
)
```

- All ten message types: text, template, media, buttons, list, CTA, location, reaction
- No third-party dependencies
- `ViveError` / `ViveAuthError` / `ViveRateLimitError` / `ViveValidationError`
- Automatic retry of `429` and `5xx` with backoff; never retries `4xx`
- Constant-time webhook signature verification

Full documentation: <https://docs.routme.io>. Product: <https://routme.io>.
