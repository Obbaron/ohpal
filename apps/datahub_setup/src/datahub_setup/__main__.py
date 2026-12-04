# `python -m datahub_setup` and the packaged app (absolute import: PyInstaller
# runs this file as a top-level script).
if __name__ == "__main__":
    from datahub_setup import main

    main()
