import { SignUp } from "@clerk/nextjs";
import { Suspense } from "react";

export default function SignUpPage() {
  return (
    <main id="main" className="flex w-full flex-1 items-center justify-center py-12">
      <Suspense>
        <SignUp />
      </Suspense>
    </main>
  );
}
