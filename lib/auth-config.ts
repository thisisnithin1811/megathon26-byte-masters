// Clerk is switched on only when both keys are configured; otherwise the app runs in demo mode
// (no sign-in, one shared "demo-user" identity) so it can be shown before keys are set up.
export const clerkEnabled = Boolean(process.env.NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY);

export const DEMO_USER_ID = "demo-user";
