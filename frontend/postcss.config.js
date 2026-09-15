/**
 * Tailwind CSS v4 is wired through its dedicated PostCSS plugin.
 * v4 is CSS-first: theme tokens live in `src/index.css` under `@theme`,
 * so there is no `tailwind.config.js`.
 */
export default {
  plugins: {
    '@tailwindcss/postcss': {},
  },
};
