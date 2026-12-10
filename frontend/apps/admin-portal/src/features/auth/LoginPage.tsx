import { useState } from "react";
import { z } from "zod";
import { FormField, SchemaForm } from "@ubp/form-builder";
import { Button, Card } from "@ubp/ui";

const loginSchema = z.object({
  email: z.string().email("Enter a valid corporate email address."),
  password: z.string().min(8, "Password must be at least 8 characters."),
});

type LoginFormValues = z.infer<typeof loginSchema>;

export function LoginPage() {
  const [notice, setNotice] = useState<string | null>(null);

  const handleSubmit = (values: LoginFormValues) => {
    setNotice(
      `Validated credentials format for ${values.email}. Full JWT authentication will be wired in Phase 1.`
    );
  };

  return (
    <div className="mx-auto max-w-md py-12">
      <Card>
        <h1 className="text-xl font-semibold text-slate-900 dark:text-white">
          Sign in to Admin Portal
        </h1>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
          Internal ERP &amp; Solution Building Studio authentication.
        </p>

        <div className="mt-6">
          <SchemaForm<LoginFormValues>
            schema={loginSchema}
            defaultValues={{ email: "", password: "" }}
            onSubmit={handleSubmit}
          >
            {({ register, formState: { errors } }) => (
              <>
                <FormField id="email" label="Work Email" error={errors.email?.message}>
                  <input
                    id="email"
                    type="email"
                    autoComplete="email"
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none dark:border-slate-700 dark:bg-slate-800 dark:text-white"
                    {...register("email")}
                  />
                </FormField>

                <FormField id="password" label="Password" error={errors.password?.message}>
                  <input
                    id="password"
                    type="password"
                    autoComplete="current-password"
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none dark:border-slate-700 dark:bg-slate-800 dark:text-white"
                    {...register("password")}
                  />
                </FormField>

                <Button type="submit" className="w-full">
                  Sign In
                </Button>
              </>
            )}
          </SchemaForm>
        </div>

        {notice && (
          <div className="mt-4 rounded-lg border border-indigo-200 bg-indigo-50 p-3 text-xs text-indigo-800 dark:border-indigo-900 dark:bg-indigo-950 dark:text-indigo-200">
            {notice}
          </div>
        )}
      </Card>
    </div>
  );
}
