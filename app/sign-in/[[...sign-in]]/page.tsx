import { SignIn } from "@clerk/nextjs";
import { Suspense } from "react";

export default function SignInPage() {
  return (
    <main id="main" className="flex w-full flex-1 items-center justify-center py-12">
      <Suspense>
        <SignIn />
      </Suspense>
    </main>
  );
}
