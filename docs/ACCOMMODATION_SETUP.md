# Campus and building setup

In **Institution → Universities**, optionally choose a default IANA timezone. It provides a starting suggestion for new campuses. Saved campuses retain their own timezone for housing deadlines.

For a campus, select the country, then the region and city/locality. Search the city list by local or ASCII name. Choose **Other / Not listed** to enter a missing name, or **Not applicable** when the address has no region. Enter the street address separately. Accept the suggested timezone or choose any valid IANA timezone. A campus may be in a different country from the university's other campuses.

The repository ships 247 compressed country reference files derived from the GeoNames December 10, 2026 cities500 extract and admin1 codes. Cities500 is a populated-place subset. Region classifications, spellings and locality coverage vary. The files are distributed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) and contain modified data from [GeoNames](https://www.geonames.org/export/). The [source manifest](../apps/accommodations/geonames_data/source.json) records checksums. There are no runtime external requests.

To refresh, download `admin1CodesASCII.txt` and `cities500.zip` from the [official dump directory](https://download.geonames.org/export/dump/), then generate shards into a fresh staging directory for review and replacement.

```powershell
python scripts/prepare_geonames.py path/to/admin1CodesASCII.txt path/to/cities500.zip --output path/to/generated-geonames
```

After saving a building, select **Set up floors and rooms** on its detail page or use **Save and set up floors and rooms** during creation. The setup adds new floors and leaves existing floors in place. The maximum rooms per floor is its ongoing capacity and rooms to generate is the initial inventory. Six new floors with twenty generated rooms each and a two-bed configuration result in six floors, 120 rooms and 240 beds. Enter zero rooms to create floors only.

Each submission is limited to 30 new floors, 300 new rooms and 1,200 new beds, subject to the building's remaining floor slots and room capacity. Administrators and the assigned active building manager can generate inventory. The setup validates the reviewed floor inventory and bed capacity again before writing. Reload the form if a concurrent change makes the submission stale.
