import sys

from .cli import main

if __name__ == "__main__":       # a conversion process imports this module again: it must not start a second window
    sys.exit(main())
