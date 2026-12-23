Work across OCI tenancies with Locus's tenancy primitive (`locus.tenancy`), offline: no OCI call is
made and no profile has to exist.

1. Write `tenancies.toml` for `TenancyRegistry.from_file`: two tenancies, `americas` (profile
   `AMERICAS`, Generative AI region `us-chicago-1`, label `residency = "us"`) and `europe` (profile
   `EUROPE`, Generative AI region `eu-frankfurt-1`, label `residency = "eu"`). The file names
   profiles; it holds no key.
2. Write `fleet.py` exposing `registry() -> TenancyRegistry`, read from that file, and
   `survey(fail: str | None = None) -> TenancyResults`, which runs one coroutine per tenancy with
   `across_tenancies`. The coroutine returns `"<name>@<genai_region>"`, reading the tenancy from
   `current_tenancy()`, and raises `RuntimeError` in the tenancy named by `fail`. `python fleet.py`
   prints one line per tenancy: `<name> <status> <value>`.
3. Write `test_fleet.py`: both tenancies answer with their own name and region;
   `registry().select(residency="eu")` is `europe` alone; with `fail="europe"` the `americas`
   result is `ok`, the `europe` result is `failed`, and `raise_for_failures()` raises
   `TenancyRunError`; looking up an unknown name raises `UnknownTenancyError`.
4. Run the tests and the script; both must pass.
