/**
 * Left navigation rail.
 *
 * Sections that do not exist yet are rendered as disabled text, not links,
 * so nothing in the interface leads to a dead route.
 */

import { NavLink } from 'react-router-dom'

import { navItems } from '@/navigation'

export function SideNav() {
  return (
    <nav className="shell__rail" aria-label="Dashboard sections">
      <ul className="nav__group">
        {navItems.map((item) =>
          item.available && item.path ? (
            <li key={item.id}>
              <NavLink
                to={item.path}
                end
                className={({ isActive }) =>
                  isActive ? 'nav__link nav__link--active' : 'nav__link'
                }
              >
                {item.label}
              </NavLink>
            </li>
          ) : (
            <li key={item.id}>
              <span className="nav__link nav__link--pending" aria-disabled="true">
                {item.label}
              </span>
            </li>
          ),
        )}
      </ul>
    </nav>
  )
}
