import React from 'react';
import {
  ActivityIcon,
  BarChartIcon,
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
    { id: 'exercises', label: 'Exercise Catalog', icon: DumbbellIcon },
  ];

  const physioLinks = [
    { id: 'physio-dashboard', label: 'Patient Roster', icon: StethoscopeIcon },
    { id: 'exercises', label: 'Exercise Catalog', icon: DumbbellIcon },
    { id: 'progress', label: 'Clinical Analytics', icon: BarChartIcon },
  ];

  const patientLinks = [
    { id: 'patient-dashboard', label: 'Dashboard', icon: ActivityIcon },
    { id: 'exercises', label: 'Exercise Library', icon: DumbbellIcon },
    { id: 'session', label: 'Live AI Session', icon: PlayIcon },
    { id: 'progress', label: 'Recovery Progress', icon: BarChartIcon },
  ];

  const publicLinks = [
    { id: 'exercises', label: 'Exercise Catalog', icon: DumbbellIcon },
  ];

  const userRole = isAuthenticated ? user?.role : null;
  let links = publicLinks;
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
  const displayRole = userRole ? getRoleDisplayLabel(userRole) : 'Public Catalog';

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
