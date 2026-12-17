# Grocer status

## December 17, 2026

- Karan approved a complete application rebuild and requested the old implementation be removed in one cut.
- The old backend, tests, project verification skill, local schema scripts and deployment configuration have been removed from the working tree. The `web/` website has been restored for reuse, but its backend-dependent flows are not verified. The new backend has not been built; shopping cannot run.
- The previously applied migration files `001`–`010`, project documentation, Swiggy reference and Git history are retained. External databases, customer accounts and hosted services were not changed.
- The approved direction and work order are in [SPEC.md](SPEC.md) and [BUILD-TICKETS.md](BUILD-TICKETS.md). One Groq interpretation per ordinary shopping message is a target, not a verified result.
- No tests can verify the new app yet. Historical results and the old implementation remain in Git at `ecd3578`; they are not evidence that the rebuild works. No new live provider calls were made for the rebuild.
