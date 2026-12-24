import React from "react";
import { Navigate, useLocation } from "react-router-dom";
import { AccessDeniedState, LoadingSkeleton } from "@/components/ui/StatePanels";
import { useAuth } from "@/features/auth/AuthContext";

export const RequireAuth: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { isAuthenticated, isLoading } = useAuth();
  const location = useLocation();

  if (isLoading) {
    return (
      <div className="min-h-screen bg-[#080c14] flex items-center justify-center p-8">
        <div className="w-full max-w-sm">
          <LoadingSkeleton lines={4} />
        </div>
      </div>
    );
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" state={{ from: location.pathname }} replace />;
  }

  return <>{children}</>;
};

export const RequirePermission: React.FC<{
  permission?: string;
  children: React.ReactNode;
}> = ({ permission, children }) => {
  const { hasPermission } = useAuth();
  if (permission && !hasPermission(permission)) {
    return <AccessDeniedState requiredPermission={permission} />;
  }
  return <>{children}</>;
};
