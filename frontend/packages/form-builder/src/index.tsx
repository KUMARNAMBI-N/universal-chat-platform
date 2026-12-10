import React from "react";
import {
  useForm,
  type DefaultValues,
  type FieldValues,
  type SubmitHandler,
  type UseFormReturn,
} from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import type { ZodType, ZodTypeDef } from "zod";

export interface SchemaFormProps<TValues extends FieldValues> {
  schema: ZodType<TValues, ZodTypeDef, TValues>;
  defaultValues?: DefaultValues<TValues>;
  onSubmit: SubmitHandler<TValues>;
  className?: string;
  children: (form: UseFormReturn<TValues>) => React.ReactNode;
}

export function SchemaForm<TValues extends FieldValues>({
  schema,
  defaultValues,
  onSubmit,
  className = "space-y-4",
  children,
}: SchemaFormProps<TValues>) {
  const form = useForm<TValues>({
    resolver: zodResolver(schema),
    defaultValues,
  });

  return (
    <form className={className} onSubmit={form.handleSubmit(onSubmit)} noValidate>
      {children(form)}
    </form>
  );
}

export function FormField({
  id,
  label,
  error,
  children,
}: {
  id: string;
  label: string;
  error?: string;
  children: React.ReactNode;
}) {
  return (
    <div className="space-y-1.5">
      <label
        htmlFor={id}
        className="block text-sm font-medium text-slate-700 dark:text-slate-300"
      >
        {label}
      </label>
      {children}
      {error && (
        <p role="alert" className="text-xs text-rose-600 dark:text-rose-400">
          {error}
        </p>
      )}
    </div>
  );
}
