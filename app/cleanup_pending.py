"""Delete expired pending sign-ins when explicitly invoked by an operator."""
import os
import sys

import psycopg


def main() -> int:
    if sys.argv[1:] != ['--execute'] or not os.getenv('DATABASE_URL'):
        print('Cleanup requires --execute and DATABASE_URL.', file=sys.stderr)
        return 2
    try:
        with psycopg.connect(os.environ['DATABASE_URL']) as conn:
            result = conn.execute(
                'DELETE FROM public.pending_credentials WHERE expires_at <= extract(epoch from now())'
            )
            count = result.rowcount
    except psycopg.Error:
        print('Pending sign-in cleanup failed.', file=sys.stderr)
        return 1
    print(f'Expired pending sign-ins removed: {count}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
