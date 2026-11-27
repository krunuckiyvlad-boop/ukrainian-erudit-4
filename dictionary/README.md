# VESUM dictionary data

This directory is intentionally not populated with a small hand-curated substitute. Run `python prepare_dictionary.py` to clone the official `brown-uk/dict_uk` source at the pinned release and use its documented `./gradlew expand` pipeline to generate `out/words_spell.txt`.

The upstream README specifies JDK 11+ and approximately 5 GiB of free RAM. Generated data are excluded from Git by `.gitignore`; deployers must make them available in the service image/build environment. The server fails closed and refuses to start games without the generated list.
