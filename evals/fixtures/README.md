# Independent review labels

Each case in `cases.json` contains the exact input, applicable dialects, expected findings and the reason for its label. Case numbers 01–40 follow the implementation specification. The separate fixture expansion covers procedural syntax, parser limits, diff classification and additional valid syntax. Cases marked `held_out` are excluded from examples and provider prompts.

The wheel includes the same fixture file so that `sql-review evaluate --suite all` works away from a checkout.
