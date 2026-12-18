import sys

if "--self-test" in sys.argv:              # 1.8.8: headless check of an installed copy (writes a JSON result)
    from accio.selftest import main as self_test
    sys.exit(self_test(sys.argv))

from accio.gui import main  # noqa: E402

main()
