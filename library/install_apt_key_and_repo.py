#!/usr/bin/python
# -*- coding: utf-8 -*-

# Copyright (c) 2023-2026 Jannik Lipke
# MIT License (see LICENSE or https://opensource.org/license/mit)

from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = r"""
---
module: install_apt_key_and_repo
short_description: Add a third-party APT repository together with its signing key
description:
  - Downloads the OpenPGP signing key of an APT repository into a dedicated keyring
    file (default C(/etc/apt/keyrings/<name>.asc) or C(.gpg)) and adds the repository
    to C(/etc/apt/sources.list.d/) with C(Signed-By) pointing to that keyring.
  - Does not use the deprecated C(apt-key) and does not put keys into the global
    C(/etc/apt/trusted.gpg.d/), so the key is only trusted for this one repository.
  - Writes files only if their content differs, so the module is idempotent.
  - Runs C(apt-get update) only if something changed (see O(update_cache)).
version_added: "2.0.0"
author:
  - Jannik Lipke (@Jannik99)
options:
  name:
    description:
      - Name of the repository. Used for the file names of the keyring and the source file.
      - May only contain letters, digits, C(.), C(_) and C(-).
    type: str
    required: true
    aliases: [repo_name]
  key_url:
    description:
      - URL of the repository signing key, ASCII-armored or binary OpenPGP.
      - Required if O(state=present).
      - Armored keys are stored as C(.asc), binary keys as C(.gpg). APT reads both
        directly, so C(gpg) is not needed on the target host.
    type: str
  repo_url:
    description:
      - Base URL of the repository, for example C(https://apt.postgresql.org/pub/repos/apt).
      - Required if O(state=present).
    type: str
  suite:
    description:
      - Suite (distribution) of the repository, for example C(bookworm) or C(jammy-pgdg).
      - Defaults to the codename of the target host from C(/etc/os-release).
      - If the value ends with C(/), the repository is treated as a flat repository
        and O(components) is ignored.
    type: str
  distribution_codename:
    description:
      - Deprecated, kept for playbooks written for version 1 of this module.
      - If set and O(suite) is not set, the suite becomes C(<distribution_codename>-<name>),
        which is what version 1 did.
      - Use O(suite) instead.
    type: str
  components:
    description:
      - Repository components.
    type: list
    elements: str
    default: [main]
  architectures:
    description:
      - Restrict the repository to these architectures, for example C([amd64]).
      - By default APT uses all architectures configured on the host.
    type: list
    elements: str
  format:
    description:
      - C(deb822) writes C(/etc/apt/sources.list.d/<name>.sources) (recommended, APT >= 1.1).
      - C(one_line) writes C(/etc/apt/sources.list.d/<name>.list) in the classic
        C(deb [signed-by=...] ...) format.
      - A file of the other format with the same name is removed, so the repository
        is never configured twice.
    type: str
    choices: [deb822, one_line]
    default: deb822
  keyring_dir:
    description:
      - Directory for the keyring file. Created with mode C(0755) if missing.
    type: path
    default: /etc/apt/keyrings
  update_cache:
    description:
      - Run C(apt-get update) after a change.
    type: bool
    default: true
  validate_certs:
    description:
      - Validate the TLS certificate when downloading the key.
    type: bool
    default: true
  state:
    description:
      - V(present) adds the key and repository, V(absent) removes both files.
    type: str
    choices: [present, absent]
    default: present
notes:
  - Needs root on the target host, so run the task with C(become).
  - Supports check mode and diff mode.
  - The key is downloaded on every run (also in check mode) to compare it with the
    installed one. Only use HTTPS URLs you trust.
requirements:
  - APT >= 1.4 (Debian 9, Ubuntu 18.04 or newer) for C(.asc) keyrings and C(Signed-By).
"""

EXAMPLES = r"""
- name: Add the PostgreSQL repository (PGDG)
  become: true
  install_apt_key_and_repo:
    name: pgdg
    key_url: https://www.postgresql.org/media/keys/ACCC4CF8.asc
    repo_url: https://apt.postgresql.org/pub/repos/apt
    suite: "{{ ansible_facts['distribution_release'] }}-pgdg"

- name: Add the Docker repository for amd64 only, classic one-line format
  become: true
  install_apt_key_and_repo:
    name: docker
    key_url: https://download.docker.com/linux/debian/gpg
    repo_url: https://download.docker.com/linux/debian
    components: [stable]
    architectures: [amd64]
    format: one_line

- name: Remove the repository and its key again
  become: true
  install_apt_key_and_repo:
    name: pgdg
    state: absent
"""

RETURN = r"""
key_path:
  description: Path of the keyring file.
  returned: always
  type: str
  sample: /etc/apt/keyrings/pgdg.asc
source_path:
  description: Path of the source file.
  returned: always
  type: str
  sample: /etc/apt/sources.list.d/pgdg.sources
source_content:
  description: Content written to (or expected in) the source file.
  returned: when O(state=present)
  type: str
  sample: "Types: deb\nURIs: https://apt.postgresql.org/pub/repos/apt\nSuites: bookworm-pgdg\nComponents: main\nSigned-By: /etc/apt/keyrings/pgdg.asc\n"
removed_files:
  description: Files that were (or would be in check mode) removed.
  returned: always
  type: list
  elements: str
  sample: [/etc/apt/sources.list.d/pgdg.list]
cache_updated:
  description: Whether C(apt-get update) was run.
  returned: always
  type: bool
  sample: true
"""

import os
import re
import tempfile

from ansible.module_utils.basic import AnsibleModule
from ansible.module_utils.common.text.converters import to_bytes, to_native, to_text
from ansible.module_utils.urls import fetch_url

SOURCES_DIR = "/etc/apt/sources.list.d"
NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
ARMOR_HEADER = b"-----BEGIN PGP PUBLIC KEY BLOCK-----"
KEY_EXTENSIONS = (".asc", ".gpg")
SOURCE_EXTENSIONS = {"deb822": ".sources", "one_line": ".list"}


def read_file(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except (IOError, OSError):
        return None


def detect_codename():
    data = read_file("/etc/os-release")
    if data is None:
        return None
    for line in to_text(data).splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip() == "VERSION_CODENAME":
            return value.strip().strip("\"'") or None
    return None


def download_key(module, url):
    resp, info = fetch_url(module, url, method="GET")
    status = info.get("status", -1)
    if resp is None or status != 200:
        module.fail_json(
            msg="Failed to download the key from %s: HTTP %s %s" % (url, status, info.get("msg", "")),
        )
    data = resp.read()
    stripped = data.lstrip()
    if stripped.startswith(ARMOR_HEADER):
        # Normalise line endings, APT is picky about armored files.
        text = to_text(stripped).replace("\r\n", "\n").strip() + "\n"
        return to_bytes(text), ".asc"
    # Binary OpenPGP: first byte is a packet tag with bit 7 set (public key packet = tag 6).
    if data and (bytearray(data[:1])[0] & 0x80):
        first = bytearray(data[:1])[0]
        tag = (first & 0x3F) if first & 0x40 else ((first >> 2) & 0x0F)
        if tag == 6:
            return data, ".gpg"
    module.fail_json(
        msg="The file at %s is not an OpenPGP public key (neither ASCII-armored nor binary). "
            "Check key_url; maybe it points to an HTML page." % url,
    )


def build_source(params, suite, key_path):
    flat = suite.endswith("/")
    components = [] if flat else params["components"]
    archs = params["architectures"] or []
    if params["format"] == "deb822":
        lines = [
            "Types: deb",
            "URIs: %s" % params["repo_url"],
            "Suites: %s" % suite,
        ]
        if components:
            lines.append("Components: %s" % " ".join(components))
        if archs:
            lines.append("Architectures: %s" % " ".join(archs))
        lines.append("Signed-By: %s" % key_path)
        return "\n".join(lines) + "\n"
    options = []
    if archs:
        options.append("arch=%s" % ",".join(archs))
    options.append("signed-by=%s" % key_path)
    parts = ["deb", "[%s]" % " ".join(options), params["repo_url"], suite] + components
    return " ".join(parts) + "\n"


def write_atomic(module, path, content, mode):
    directory = os.path.dirname(path)
    try:
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=".%s." % os.path.basename(path))
        with os.fdopen(fd, "wb") as f:
            f.write(content)
        os.chmod(tmp, mode)
    except (IOError, OSError) as e:
        module.fail_json(msg="Cannot write %s: %s. Does the task run as root (become: true)?" % (path, to_native(e)))
    module.atomic_move(tmp, path)


def remove(module, path):
    try:
        os.remove(path)
    except (IOError, OSError) as e:
        module.fail_json(msg="Cannot remove %s: %s. Does the task run as root (become: true)?" % (path, to_native(e)))


def main():
    module = AnsibleModule(
        argument_spec=dict(
            name=dict(type="str", required=True, aliases=["repo_name"]),
            key_url=dict(type="str", no_log=False),
            repo_url=dict(type="str"),
            suite=dict(type="str"),
            distribution_codename=dict(type="str"),
            components=dict(type="list", elements="str", default=["main"]),
            architectures=dict(type="list", elements="str"),
            format=dict(type="str", choices=["deb822", "one_line"], default="deb822"),
            keyring_dir=dict(type="path", default="/etc/apt/keyrings"),
            update_cache=dict(type="bool", default=True),
            validate_certs=dict(type="bool", default=True),
            state=dict(type="str", choices=["present", "absent"], default="present"),
        ),
        required_if=[("state", "present", ["key_url", "repo_url"])],
        mutually_exclusive=[("suite", "distribution_codename")],
        supports_check_mode=True,
    )
    p = module.params
    name = p["name"]
    if not NAME_RE.match(name):
        module.fail_json(msg="Invalid name %r: only letters, digits, '.', '_' and '-' are allowed." % name)

    key_paths = [os.path.join(p["keyring_dir"], name + ext) for ext in KEY_EXTENSIONS]
    source_paths = dict((fmt, os.path.join(SOURCES_DIR, name + ext)) for fmt, ext in SOURCE_EXTENSIONS.items())
    source_path = source_paths[p["format"]]

    result = dict(changed=False, key_path=None, source_path=source_path, removed_files=[], cache_updated=False)
    diffs = []
    to_write = []
    to_remove = []

    if p["state"] == "present":
        if p["suite"]:
            suite = p["suite"]
        elif p["distribution_codename"]:
            suite = "%s-%s" % (p["distribution_codename"], name)
            module.deprecate("'distribution_codename' is deprecated, set 'suite: %s' instead." % suite,
                             version="3.0.0")
        else:
            suite = detect_codename()
            if not suite:
                module.fail_json(msg="Could not read VERSION_CODENAME from /etc/os-release. Please set 'suite'.")
        if not suite.endswith("/") and not p["components"]:
            module.fail_json(msg="'components' must not be empty unless 'suite' is a flat repository ending with '/'.")

        key_data, key_ext = download_key(module, p["key_url"])
        key_path = os.path.join(p["keyring_dir"], name + key_ext)
        source = build_source(p, suite, key_path)
        result["key_path"] = key_path
        result["source_content"] = source

        if read_file(key_path) != key_data:
            to_write.append((key_path, key_data, 0o644))
            diffs.append(dict(before_header=key_path, after_header=key_path,
                              before="" if read_file(key_path) is None else "<old key>\n", after="<new key>\n"))
        old_source = read_file(source_path)
        if old_source != to_bytes(source):
            to_write.append((source_path, to_bytes(source), 0o644))
            diffs.append(dict(before_header=source_path, after_header=source_path,
                              before=to_text(old_source or b""), after=source))
        to_remove = [k for k in key_paths if k != key_path] + [s for s in source_paths.values() if s != source_path]
    else:
        result["key_path"] = key_paths[0]
        to_remove = key_paths + list(source_paths.values())

    to_remove = [path for path in to_remove if os.path.exists(path)]
    for path in to_remove:
        diffs.append(dict(before_header=path, after_header=path, before=to_text(read_file(path) or b""), after=""))

    result["removed_files"] = to_remove
    result["changed"] = bool(to_write or to_remove)
    if module._diff:
        result["diff"] = diffs

    if module.check_mode or not result["changed"]:
        module.exit_json(**result)

    if to_write and not os.path.isdir(p["keyring_dir"]):
        try:
            os.makedirs(p["keyring_dir"], 0o755)
        except OSError as e:
            module.fail_json(msg="Cannot create %s: %s. Does the task run as root (become: true)?"
                             % (p["keyring_dir"], to_native(e)))
    for path, content, mode in to_write:
        write_atomic(module, path, content, mode)
    for path in to_remove:
        remove(module, path)

    if p["update_cache"]:
        apt_get = module.get_bin_path("apt-get", required=True)
        rc, out, err = module.run_command([apt_get, "update"])
        if rc != 0:
            module.fail_json(
                msg="Files were written, but 'apt-get update' failed. Check repo_url, suite and components.",
                rc=rc, stdout=out, stderr=err, **result
            )
        # apt-get update exits 0 on some signature/404 problems and only warns.
        if p["repo_url"] and re.search(r"^(W|E): .*%s" % re.escape(p["repo_url"]), err or "", re.MULTILINE):
            module.warn("apt-get update reported problems for this repository:\n%s" % err.strip())
        result["cache_updated"] = True

    module.exit_json(**result)


if __name__ == "__main__":
    main()
