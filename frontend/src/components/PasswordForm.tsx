import { useMutation } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { useAuth } from "../contexts/AuthContext";
import { useToast } from "../contexts/ToastContext";
import { api } from "../services/api";
import { Button, Field } from "./ui";

const BLANK = { current: "", next: "", again: "" };

export function PasswordForm({ login }: { login: string }) {
  const { setUser } = useAuth();
  const toast = useToast();
  const [form, setForm] = useState(BLANK);
  const [touched, setTouched] = useState(false);
  const change = useMutation({
    mutationFn: () => api.changePassword({ current_password: form.current, new_password: form.next }),
    onSuccess: ({ user }) => { setUser(user); setForm(BLANK); setTouched(false); toast("Password changed. Other devices were signed out."); },
  });
  const errors = {
    current: form.current ? undefined : "Enter your current password.",
    next: form.next.length >= 10 ? undefined : "Use at least 10 characters.",
    again: form.again === form.next ? undefined : "The two new passwords are different.",
  };
  function submit(event: FormEvent) {
    event.preventDefault();
    setTouched(true);
    if (!errors.current && !errors.next && !errors.again) change.mutate();
  }
  const input = (key: keyof typeof BLANK, label: string, autoComplete: string, hint?: string) => (
    <Field label={label} hint={hint} error={touched ? errors[key] : undefined}>
      {(p) => <input {...p} type="password" className="field" autoComplete={autoComplete} maxLength={128} value={form[key]} onChange={(e) => setForm({ ...form, [key]: e.target.value })} />}
    </Field>
  );
  return (
    <form onSubmit={submit} noValidate className="panel p-5">
      <h2 className="font-semibold">Change password</h2>
      <p className="mt-0.5 text-sm text-ink-2">Your other devices will be signed out.</p>
      <input type="text" name="username" autoComplete="username" value={login} readOnly hidden />{/* tells password managers which account this is */}
      <div className="mt-4 grid items-start gap-5 sm:grid-cols-3">
        {input("current", "Current password", "current-password")}
        {input("next", "New password", "new-password", "At least 10 characters.")}
        {input("again", "New password again", "new-password")}
      </div>
      {change.error && <p role="alert" className="mt-4 rounded-lg bg-bad-soft px-3 py-2 text-sm text-bad">{change.error.message}</p>}
      <Button type="submit" className="mt-5" loading={change.isPending}>Change password</Button>
    </form>
  );
}
