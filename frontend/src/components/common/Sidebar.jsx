import React from 'react';
import {
  ActivityIcon,
  BarChartIcon,
  BellIcon,
  CalendarIcon,
  CreditCardIcon,
  DumbbellIcon,
  PlayIcon,
  ShieldCheckIcon,
  StethoscopeIcon,
} from './Icons';
import { useAuth } from '../../context/AuthContext';
import {
  getRoleDisplayLabel,
  isAdminRole,
  isPatientRole,
  isPhysioRole,
} from '../../utils/roles';

const Sidebar = ({ activePage, onNavigate }) => {
  const { user, isAuthenticated } = useAuth();

  const adminLinks = [
    { id: 'admin-dashboard', label: 'Admin Dashboard', icon: ShieldCheckIcon },
    { id: 'admin-appointments', label: 'Appointments', icon: CalendarIcon },
    { id: 'admin-billing', label: 'Billing & Payments', icon: CreditCardIcon },
    { id: 'admin-reports', label: 'Reports & Exports', icon: BarChartIcon },
    { id: 'admin-exercises', label: 'Exercise Management', icon: DumbbellIcon },
    { id: 'admin-clinic-settings', label: 'Clinic Profile', icon: ActivityIcon },
    { id: 'notifications', label: 'Notifications', icon: BellIcon },
  ];

  const physioLinks = [
    { id: 'physio-dashboard', label: 'Patient Roster', icon: StethoscopeIcon },
    { id: 'physio-appointments', label: 'Appointments', icon: CalendarIcon },
    { id: 'physio-reports', label: 'Caseload Reports', icon: BarChartIcon },
    { id: 'exercises', label: 'Exercise Catalog', icon: DumbbellIcon },
    { id: 'progress', label: 'Clinical Analytics', icon: BarChartIcon },
    { id: 'notifications', label: 'Notifications', icon: BellIcon },
  ];

  const patientLinks = [
    { id: 'patient-dashboard', label: 'Dashboard', icon: ActivityIcon },
    { id: 'exercises', label: 'Exercise Library', icon: DumbbellIcon },
    { id: 'session', label: 'Live AI Session', icon: PlayIcon },
    { id: 'progress', label: 'Recovery Progress', icon: BarChartIcon },
    { id: 'patient-appointments', label: 'Appointments', icon: CalendarIcon },
    { id: 'patient-billing', label: 'My Billing', icon: CreditCardIcon },
    { id: 'notifications', label: 'Notifications', icon: BellIcon },
  ];

  const userRole = isAuthenticated ? user?.role : null;
  let links = [];
  if (isAdminRole(userRole)) {
    links = adminLinks;
  } else if (isPhysioRole(userRole)) {
    links = physioLinks;
  } else if (isPatientRole(userRole)) {
    links = patientLinks;
  }

  const initials = user?.full_name
    ? user.full_name.split(' ').filter(Boolean).map((p) => p[0]).join('').slice(0, 2).toUpperCase()
    : (isAdminRole(userRole) ? 'AD' : isPhysioRole(userRole) ? 'PT' : isPatientRole(userRole) ? 'PA' : 'G');

  const displayName = user?.full_name || 'Guest Visitor';
  const displayRole = userRole ? getRoleDisplayLabel(userRole) : 'Sign In Required';

  return (
    <aside className="sidebar">
      {/* User profile card */}
      <div className="sidebar-user-card">
        <div className="sidebar-avatar">
          {initials}
        </div>
        <div>
          <div className="sidebar-user-name">
            {displayName}
          </div>
          <div className="sidebar-user-role">
            {displayRole}
          </div>
        </div>
      </div>

      {/* Nav groups */}
      <div className="sidebar-nav">
        <div className="sidebar-label">Navigation</div>
        {links.map((link) => {
          const Icon = link.icon;
          const isActive = activePage === link.id;
          return (
            <button
              key={link.id}
              className={`sidebar-link ${isActive ? 'active' : ''}`}
              onClick={() => onNavigate(link.id)}
            >
              <Icon size={18} />
              <span>{link.label}</span>
            </button>
          );
        })}
      </div>
    </aside>
  );
};

export default Sidebar;
