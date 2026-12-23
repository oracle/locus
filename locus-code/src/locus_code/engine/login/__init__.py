# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Signing in to a model provider: ``locus login`` and ``/login``.

The person picks a provider and connects it the way that provider works:

- an API key (Anthropic, OpenAI, OpenRouter and the other hosted providers);
- a URL and a key, for any endpoint that speaks the OpenAI or the Anthropic
  API: a gateway, a proxy, a local server;
- the Oracle Cloud sign-in in the browser, for OCI Generative AI;
- the same Oracle Cloud sign-in and an endpoint, for a model hosted on a
  Dedicated AI Cluster.

The same steps run in a terminal and inside a session: this module asks its
questions through a :class:`Prompter`, and each of the two has one. A key is
asked for with ``secret=True``, which a prompter must not echo or keep.

Before a key is stored it is tried against the provider. A key the provider
rejects is not stored; one that could not be tried (no network, an endpoint
without a model list) is stored only if the person says so.
"""

from locus_code.engine.login.base import CANCELLED, Checked, Option
from locus_code.engine.login.checking import check, normal_url, offered_models, suggested_name
from locus_code.engine.login.entry import login, logout, summary

__all__ = [
    "CANCELLED",
    "Checked",
    "Option",
    "check",
    "login",
    "logout",
    "normal_url",
    "offered_models",
    "suggested_name",
    "summary",
]
