# Development

## New version

Update the version in the following files:
* setup.py
* beacon_agent/__init__.py

For a new changelog date:

    date -R -u

Add a change log entry in `CHANGELOG`

Now build all packages:

    ./build-all.sh

Now tag the version and create a new release on GitHub

    git tag --sign -a vx.x.x -m "Release vx.x.x"
    git push --follow-tags
