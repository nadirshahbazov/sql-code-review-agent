# Security

The supported deployment binds to local loopback and serves the interface and API at
the same origin. Run the application with files and configuration you are authorized
to use. Limit operating-system access to its data directory and to any intentionally
saved exports. See [architecture](docs/ARCHITECTURE.md) for storage and browser session
behavior, and [providers](docs/PROVIDERS.md) for data sent in live mode.

Set provider credentials in the server process environment. Keep them out of uploads,
requests, commits and reports. Default evaluation uses offline rules and test transports.

Report vulnerabilities privately if GitHub offers **Security → Report a vulnerability**.
Otherwise contact the repository owner through the contact mechanism listed on their GitHub
profile to arrange private disclosure. Provide versions and minimal synthetic reproduction
details. Keep private data and working exploit material out of public issues.
