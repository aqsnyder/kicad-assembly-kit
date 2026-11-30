"""cli: what the two commands share: reading a command line, naming a path in a message."""
import os


def split_args(args, flags=(), valued=()):
    """({option: value}, [positionals]) of a command line. A flag's value is True; a valued option takes the next
    argument, or the text after '=' (--out DIR, --out=DIR). ValueError names an unknown option, an option given
    twice or one with no value."""
    opts, rest = {}, []
    it = iter(args)
    for a in it:
        name, eq, value = a.partition('=')
        if a in flags:
            name, value = a, True
        elif name in valued:
            if not eq:
                value = next(it, None)
                if value is None or (value.startswith('--') and (value in flags or value.partition('=')[0] in valued)):
                    raise ValueError('%s needs a value' % name)
            elif not value:
                raise ValueError('%s needs a value' % name)
        elif a.startswith('-') and a != '-':
            raise ValueError('unknown option %s' % a)
        else:
            rest.append(a)
            continue
        if name in opts:
            raise ValueError('%s is given twice' % name)
        opts[name] = value
    return opts, rest


def shown_path(path):
    """A path as a message names it: relative to the current folder where it can be, with forward slashes."""
    try:
        return os.path.relpath(path).replace(os.sep, '/')
    except ValueError:                           # another drive
        return path.replace(os.sep, '/')
