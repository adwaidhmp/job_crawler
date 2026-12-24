import { useMutation, useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Button, Field } from "../components/ui";
import { useAuth } from "../contexts/AuthContext";
import { Logo } from "../layouts/AppLayout";
import { ApiError, api } from "../services/api";

export function AuthPage() {
  const { setUser } = useAuth();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [form, setForm] = useState({ name: "", email: "", password: "" });
  const [touched, setTouched] = useState(false);
  const options = useQuery({ queryKey: ["auth-options"], queryFn: api.authOptions });
  const creating = mode === "register";
  const loginOk = creating ? /^\S+@\S+\.\S+$/.test(form.email) : form.email.trim() !== "";
  const submit = useMutation({
    mutationFn: () => (creating ? api.register(form) : api.login({ email: form.email, password: form.password })),
    onSuccess: ({ user }) => setUser(user),
  });
  const errors: Record<string, string> = submit.error instanceof ApiError ? { ...submit.error.fields } : {};
  if (touched && !loginOk) errors.email = creating ? "Enter your email address." : "Enter your username or email.";
  if (touched && form.password.length < (creating ? 10 : 1)) errors.password = creating ? "Use at least 10 characters." : "Enter your password.";

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    setTouched(true);
    if (loginOk && form.password.length >= (creating ? 10 : 1)) submit.mutate();
  }
  const set = (key: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [key]: e.target.value });
  return (
    <main className="mx-auto flex min-h-dvh max-w-sm flex-col justify-center px-4 py-10">
      <Logo />
      <h1 className="mt-8 text-xl font-semibold tracking-tight">{creating ? "Create your account" : "Sign in"}</h1>
      <p className="mt-1 text-ink-2">Search many job sources at once and see which openings fit you.</p>
      <form onSubmit={onSubmit} noValidate className="mt-6 space-y-4">
        {creating && <Field label="Name" optional error={errors.name}>{(p) => <input {...p} className="field" autoComplete="name" value={form.name} onChange={set("name")} />}</Field>}
        <Field label={creating ? "Email" : "Username or email"} error={errors.email}>{(p) => <input {...p} type={creating ? "email" : "text"} className="field" autoComplete={creating ? "email" : "username"} autoCapitalize="none" value={form.email} onChange={set("email")} />}</Field>
        <Field label="Password" hint={creating ? "At least 10 characters." : undefined} error={errors.password}>{(p) => <input {...p} type="password" className="field" autoComplete={creating ? "new-password" : "current-password"} value={form.password} onChange={set("password")} />}</Field>
        {submit.error && <p role="alert" className="rounded-lg bg-bad-soft px-3 py-2 text-sm text-bad">{submit.error.message}</p>}
        <Button type="submit" variant="primary" className="w-full" loading={submit.isPending}>{creating ? "Create account" : "Sign in"}</Button>
      </form>
      {options.data?.registration_open && <p className="mt-5 text-sm text-ink-2">{creating ? "Already have an account?" : "New here?"}{" "}
        <button type="button" className="font-medium text-accent underline" onClick={() => { setMode(creating ? "login" : "register"); setTouched(false); submit.reset(); }}>{creating ? "Sign in" : "Create an account"}</button></p>}
    </main>
  );
}
