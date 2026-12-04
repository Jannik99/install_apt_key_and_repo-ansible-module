# Ansible module: install_apt_key_and_repo

Adds a third-party APT repository and its signing key in one task, the modern way:

- the key goes into its own keyring file in `/etc/apt/keyrings/` (no deprecated `apt-key`, nothing in the global `trusted.gpg.d`),
- the repository goes into `/etc/apt/sources.list.d/<name>.sources` (deb822) or `<name>.list`, with `Signed-By` pointing to that key,
- `apt-get update` runs only when something changed.

The module is idempotent and supports check mode and diff mode. `gpg` is not needed on the target host.

## Requirements

- ansible-core 2.15 or newer on the control node
- Debian 9 / Ubuntu 18.04 or newer on the target (APT >= 1.4)
- root on the target (`become: true`)

## Usage

Copy `library/install_apt_key_and_repo.py` into a `library/` directory next to your playbook (or into a role's `library/`).

```yaml
- name: Add the PostgreSQL repository
  hosts: all
  become: true
  tasks:
    - name: Add PGDG key and repository
      install_apt_key_and_repo:
        name: pgdg
        key_url: https://www.postgresql.org/media/keys/ACCC4CF8.asc
        repo_url: https://apt.postgresql.org/pub/repos/apt
        suite: "{{ ansible_facts['distribution_release'] }}-pgdg"

    - name: Install PostgreSQL client
      ansible.builtin.apt:
        name: postgresql-client
```

## Parameters

| Parameter | Default | Description |
|---|---|---|
| `name` (alias `repo_name`) | required | Name used for the key and source file names. |
| `key_url` | – | URL of the signing key (armored or binary). Required for `state: present`. |
| `repo_url` | – | Base URL of the repository. Required for `state: present`. |
| `suite` | host codename | Suite, e.g. `bookworm` or `jammy-pgdg`. A value ending in `/` means a flat repository. |
| `components` | `[main]` | Repository components. |
| `architectures` | all | Restrict to architectures, e.g. `[amd64]`. |
| `format` | `deb822` | `deb822` (`.sources`) or `one_line` (`.list`). |
| `keyring_dir` | `/etc/apt/keyrings` | Where the key is stored. |
| `update_cache` | `true` | Run `apt-get update` after a change. |
| `validate_certs` | `true` | Validate TLS when downloading the key. |
| `state` | `present` | `present` or `absent` (removes key and source file). |
| `distribution_codename` | – | Deprecated, see below. |

Full documentation: `ansible-doc -M library install_apt_key_and_repo`.

## Upgrading from version 1

Version 1 used `sudo`, `curl` and a shared key file. Old playbooks still work, with these differences:

- `distribution_codename: jammy` + `repo_name: pgdg` still produces the suite `jammy-pgdg`, but shows a deprecation warning. Use `suite: jammy-pgdg` instead.
- Run the task with `become: true`; the module no longer calls `sudo` itself.
- The source file is now `<name>.sources` instead of `<name>.list` (set `format: one_line` to keep `.list`).
- Version 1 put the key into `/etc/apt/trusted.gpg.d/apt.custom_key.gpg`, which APT trusts for **all** repositories. The module does not delete that file because it cannot know whether something else uses it. Remove it yourself if you only used it for this module.

## Testing

`tests/test.yml` is an integration test (check mode, idempotence, format switch, error handling, removal). Run it as root on a throwaway Debian/Ubuntu host or container:

```bash
ANSIBLE_LIBRARY=library ansible-playbook -i localhost, -c local tests/test.yml
```

## License

[MIT](LICENSE) – free to use, change and share, also commercially.

This software is provided "as is", without warranty of any kind. The author is not liable for any damage or other claims arising from its use. Test it before you use it on systems that matter.
