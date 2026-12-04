// Owner: Sagor. postcss-import first so src/ui/styles.css (fonts + tokens) is inlined before Tailwind runs.
export default { plugins: { "postcss-import": {}, tailwindcss: {}, autoprefixer: {} } };
