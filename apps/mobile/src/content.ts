/**
 * All of the page copy lives here. Change these values and redeploy —
 * no other files need to be touched.
 */
export const content = {
  brand: 'Databunk',
  badge: 'Private beta',
  eyebrow: 'Launching soon',
  headline: 'Something big is coming.',
  /** The word above rendered in the accent colour. Must exist in `headline`. */
  headlineAccent: 'big',
  description:
    'Databunk moves your files from one Google Drive to another. It finds duplicates and forgotten files first, copies only what you approve, checks every copy, and shows you what could not be moved. Join the waitlist to get early access.',
  launchDate: '2027-02-01T17:00:00.000Z',
  formTitle: 'Get early access',
  inputPlaceholder: 'you@company.com',
  buttonLabel: 'Join waitlist',
  footnote: 'No spam, ever. One email when we launch — that’s it.',
  email: 'hello@databunk.com',
  /** The privacy and terms pages exist only when both are set at build time (see legal/build.mjs). */
  legal: !!(process.env.EXPO_PUBLIC_LEGAL_NAME?.trim() && process.env.EXPO_PUBLIC_LEGAL_CONTACT?.trim()),
  footer: '© 2026 Databunk. All rights reserved.',
};

export type Content = typeof content;
