import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

const NO_INLINE_STYLE = "Use Tailwind classes instead of inline styles.";
const NO_EMOJI = "Use a lucide-react icon instead of an emoji.";
const EMOJI = "/\\p{Extended_Pictographic}/u";

const eslintConfig = defineConfig([
  ...nextVitals,
  ...nextTs,
  {
    rules: {
      // Project rule: styling comes only from Tailwind classes.
      "react/forbid-dom-props": ["error", { forbid: [{ propName: "style", message: NO_INLINE_STYLE }] }],
      "react/forbid-component-props": ["error", { forbid: [{ propName: "style", message: NO_INLINE_STYLE }] }],
      // Project rule: no emoji in UI text.
      "no-restricted-syntax": [
        "error",
        { selector: `JSXText[value=${EMOJI}]`, message: NO_EMOJI },
        { selector: `Literal[value=${EMOJI}]`, message: NO_EMOJI },
        { selector: `TemplateElement[value.raw=${EMOJI}]`, message: NO_EMOJI },
      ],
    },
  },
  // Override default ignores of eslint-config-next.
  globalIgnores([
    // Default ignores of eslint-config-next:
    ".next/**",
    "out/**",
    "build/**",
    "next-env.d.ts",
  ]),
]);

export default eslintConfig;
