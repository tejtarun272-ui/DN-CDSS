/**
 * Account control for the header.
 *
 * Renders nothing at all when the server has authentication switched off. That is
 * the important behaviour: a disabled account button on a deployment that has no
 * sign-in would be an invitation to a feature that does not exist, and this
 * application is usable without an account by design.
 *
 * While the stored token is still being checked it shows a neutral placeholder
 * rather than "Sign in". Collapsing "not yet known" into "signed out" would flash
 * the wrong label at every returning user on every reload.
 */

import { useEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';

import { useAuth } from '@/lib/auth';
import { useI18n } from '@/lib/i18n';

export function AccountButton() {
  const { isEnabled, status, user, signOut } = useAuth();
  const { t } = useI18n();
  const navigate = useNavigate();
  const location = useLocation();
  const [isOpen, setOpen] = useState(false);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);

  // Navigating is an implicit dismissal.
  useEffect(() => {
    setOpen(false);
  }, [location.pathname]);

  // Escape closes and returns focus, and a click outside dismisses. Both are
  // expected of a menu button and neither is free.
  useEffect(() => {
    if (!isOpen) return;
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        setOpen(false);
        triggerRef.current?.focus();
      }
    }
    function onPointerDown(event: MouseEvent) {
      const target = event.target as Node;
      if (
        !menuRef.current?.contains(target) &&
        !triggerRef.current?.contains(target)
      ) {
        setOpen(false);
      }
    }
    window.addEventListener('keydown', onKeyDown);
    window.addEventListener('mousedown', onPointerDown);
    return () => {
      window.removeEventListener('keydown', onKeyDown);
      window.removeEventListener('mousedown', onPointerDown);
    };
  }, [isOpen]);

  if (!isEnabled) return null;

  if (status === 'loading') {
    return (
      <span
        aria-hidden="true"
        className="h-9 w-9 shrink-0 animate-pulse rounded-lg border border-line bg-subtle"
      />
    );
  }

  if (status === 'anonymous') {
    return (
      <Link className="btn-secondary shrink-0" to="/login">
        {t('auth.signIn')}
      </Link>
    );
  }

  const label = user?.display_name?.trim() || t('auth.account');
  const initial = label.charAt(0).toUpperCase();

  return (
    <div className="relative shrink-0">
      <button
        aria-expanded={isOpen}
        aria-haspopup="menu"
        aria-label={t('auth.accountMenu', { name: label })}
        className="grid h-9 w-9 place-items-center rounded-lg border border-line bg-surface text-sm
                   font-semibold text-ink-soft transition-colors hover:bg-subtle"
        onClick={() => setOpen((open) => !open)}
        ref={triggerRef}
        type="button"
      >
        <span aria-hidden="true">{initial}</span>
      </button>

      {isOpen ? (
        <div
          className="animate-fade-up absolute right-0 z-50 mt-2 w-60 overflow-hidden rounded-xl
                     border border-line bg-elevated shadow-lg"
          ref={menuRef}
          role="menu"
        >
          <div className="border-b border-line-soft px-4 py-3">
            <p className="truncate text-sm font-semibold text-ink">{label}</p>
            {/* Which methods, not the identifiers behind them. The client is never
                handed the phone number or the Google subject back. */}
            <p className="mt-0.5 text-xs text-muted">
              {t('auth.signedInWith', { methods: (user?.methods ?? []).join(', ') })}
            </p>
          </div>
          <button
            className="block w-full px-4 py-2.5 text-left text-sm text-ink-soft transition-colors hover:bg-subtle"
            onClick={async () => {
              setOpen(false);
              await signOut();
              navigate('/', { replace: true });
            }}
            role="menuitem"
            type="button"
          >
            {t('auth.signOut')}
          </button>
        </div>
      ) : null}
    </div>
  );
}
