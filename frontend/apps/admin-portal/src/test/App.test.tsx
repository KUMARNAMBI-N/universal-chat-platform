import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { AppProviders } from "@/app/providers";
import { DashboardPage } from "@/features/dashboard/DashboardPage";
import { LoginPage } from "@/features/auth/LoginPage";

describe("Admin Portal Foundation", () => {
  it("renders the three architectural planes on the dashboard", () => {
    render(
      <AppProviders>
        <MemoryRouter initialEntries={["/"]}>
          <Routes>
            <Route path="/" element={<DashboardPage />} />
          </Routes>
        </MemoryRouter>
      </AppProviders>
    );

    expect(screen.getByText("Platform Architecture Overview")).toBeInTheDocument();
    expect(screen.getByText("Plane 1: Internal ERP")).toBeInTheDocument();
    expect(screen.getByText("Plane 2: Solution Building Engine")).toBeInTheDocument();
    expect(screen.getByText("Plane 3: Client Solutions")).toBeInTheDocument();
  });

  it("validates login form inputs using Zod + React Hook Form", async () => {
    const user = userEvent.setup();
    render(
      <AppProviders>
        <LoginPage />
      </AppProviders>
    );

    await user.click(screen.getByRole("button", { name: "Sign In" }));
    expect(await screen.findByText("Enter a valid corporate email address.")).toBeInTheDocument();
    expect(
      await screen.findByText("Password must be at least 8 characters.")
    ).toBeInTheDocument();
  });
});
