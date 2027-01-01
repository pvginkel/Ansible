# Roles

One role per concern. Each role is self-contained: `defaults/`, `vars/`, `tasks/`, `handlers/`, `templates/`, `files/`, `meta/`. Its own `README.md` says what it does and where it is applied.

Most are applied to a host class by a playbook. The reusable ones, such as `keepalived` and `internal_tls`, have no host class of their own: the other roles pull them in through `include_role` with per-call vars.
